// SPDX-License-Identifier: GPL-2.0-only
/*
 * TI LM3697 backlight driver for Xiaomi Selene.
 *
 * Copyright (C) 2016 Texas Instruments
 * Copyright (C) 2021 Xiaomi Corporation
 */
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/regmap.h>
#include <linux/thermal.h>
#include "lm3697.h"
#include "mtk_disp_notify.h"
#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
#include "../../oem/misc.h"
#endif

/* J19 donor: output-bank assignment is 0x10; bank enable is 0x24. */
#define LM3697_REG_OUTPUT_CFG		0x10
#define LM3697_REG_ENABLE		0x24
#define LM3697_REG_HVLED_CFG		0x13
#define LM3697_REG_BOOST_CTRL		0x16
#define LM3697_REG_CURRENT		0x18
#define LM3697_REG_PWM_CFG		0x19
#define LM3697_REG_RAMP		0x1a
#define LM3697_REG_BOOST_CFG		0x1c
#define LM3697_REG_BRIGHTNESS_LSB	0x22
#define LM3697_REG_BRIGHTNESS_MSB	0x23

/* Former vendor HBM level 2, now Selene's fixed full-scale current. */
#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
/* J19 ti-lmu-backlight-core.c normal default; HBM is not selected here. */
#define LM3697_CURRENT_DEFAULT		0x15
#else
#define LM3697_CURRENT_DEFAULT		0x1c
#endif

struct lm3697 {
	struct device *dev;
	struct regmap *regmap;
	struct gpio_desc *enable_gpio;
	struct mutex lock;
	struct notifier_block disp_nb;
	/* Last requested level, applied again when the display turns on */
	unsigned int brightness;
	unsigned int limit_pct;
	int limit_error;
	struct thermal_cooling_device *cooler;
	unsigned int logged_requests;
	bool blanked;
	bool logged_nonzero_request;
};

#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
/* MT6768 pinctrl debug provider in the early ramdisk. Read only. */
extern void gpio_dump_regs_range(int start, int end);

static void j19_log_pins(struct lm3697 *chip, const char *stage)
{
	/* PWM candidate, reset, HWEN, ENN, ENP. No mux or GPIO requests. */
	static const int pins[] = { 43, 45, 160, 165, 169 };
	unsigned int i;

	dev_info(chip->dev, "J19 pin sample %s\n", stage);
	for (i = 0; i < ARRAY_SIZE(pins); ++i)
		gpio_dump_regs_range(pins[i], pins[i]);
}
#endif

static struct lm3697 *lm3697_chip;

static const struct regmap_config lm3697_regmap_config = {
	.reg_bits = 8,
	.val_bits = 8,
	.max_register = LM3697_REG_ENABLE,
};

static const struct reg_sequence lm3697_init_seq[] = {
#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	/* GPIO43 may already admit light. Wait for a genuine display request. */
	{ .reg = LM3697_REG_ENABLE, .def = LM3697_ENABLE_OFF },
#endif
	{ .reg = LM3697_REG_OUTPUT_CFG, .def = 0x03 },
	{ .reg = LM3697_REG_HVLED_CFG, .def = LM3697_HVLED_CFG_VAL },
	{ .reg = LM3697_REG_BOOST_CTRL, .def = 0x00 },
	{ .reg = LM3697_REG_PWM_CFG, .def = 0x03 },
	{ .reg = LM3697_REG_CURRENT, .def = LM3697_CURRENT_DEFAULT },
	{ .reg = LM3697_REG_RAMP, .def = 0x0c },
	{ .reg = LM3697_REG_BOOST_CFG, .def = 0x0e },
#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	{ .reg = LM3697_REG_BRIGHTNESS_LSB, .def = 0x00 },
	{ .reg = LM3697_REG_BRIGHTNESS_MSB, .def = 0x00 },
#else
	{ .reg = LM3697_REG_BRIGHTNESS_LSB, .def = 0x07 },
	{ .reg = LM3697_REG_BRIGHTNESS_MSB, .def = 0xff },
	{ .reg = LM3697_REG_ENABLE, .def = LM3697_ENABLE_ON },
#endif
};

/*
 * Read actual controller state, never infer LED output from successful writes.
 * Keep the original J19 electrical settings, including bank-B PWM (0x1c=0x0e).
 * Call at admission and for the first few real requests only; no polling/work.
 * The legacy symbolic names above do not match all TI register names, so log
 * numeric addresses. These configuration registers have no read-clear effects.
 */
static void lm3697_log_state(struct lm3697 *lm3697, const char *reason)
{
	unsigned int value;
	size_t i;
	int ret;

	ret = gpiod_get_value_cansleep(lm3697->enable_gpio);
	dev_info(lm3697->dev, "%s: HWEN sampled=%d requested=%u blanked=%d\n",
		 reason, ret, lm3697->brightness, lm3697->blanked);
	for (i = 0; i < ARRAY_SIZE(lm3697_init_seq); i++) {
		unsigned int reg = lm3697_init_seq[i].reg;

		ret = regmap_read(lm3697->regmap, reg, &value);
		if (ret) {
			dev_warn(lm3697->dev, "%s: reg0x%02x read failed: %d\n",
				 reason, reg, ret);
			break;
		}
		dev_info(lm3697->dev, "%s: reg0x%02x=0x%02x\n", reason, reg, value);
	}
}

/* Caller must hold lm3697->lock. */
static int __lm3697_set_brightness(struct lm3697 *lm3697,
				   unsigned int brightness)
{
	u16 code;
	int ret;

	/* The LED class, direct J19 requests and unblank all converge here. */
	brightness = min(brightness, LM3697_MAX_BRT * lm3697->limit_pct / 100);
	code = lm3697_brightness_lut[brightness];

	/* Disable first on blank. Enable only after the limited code is set. */
	if (!brightness) {
		ret = regmap_write(lm3697->regmap, LM3697_REG_ENABLE, LM3697_ENABLE_OFF);
		if (ret)
			return ret;
	}
	ret = regmap_write(lm3697->regmap, LM3697_REG_HVLED_CFG,
			   LM3697_HVLED_CFG_VAL);
	if (!ret)
		ret = regmap_update_bits(lm3697->regmap, LM3697_REG_BRIGHTNESS_LSB,
					 LM3697_BANK_LSB_MASK, code & LM3697_BANK_LSB_MASK);
	if (!ret)
		ret = regmap_write(lm3697->regmap, LM3697_REG_BRIGHTNESS_MSB, code >> 3);
	if (!ret && brightness)
		ret = regmap_write(lm3697->regmap, LM3697_REG_ENABLE, LM3697_ENABLE_ON);
	return ret;
}

int lm3697_set_brightness(int brightness, int div)
{
	struct lm3697 *lm3697 = READ_ONCE(lm3697_chip);
	int ret;

	if (!lm3697)
		return -ENODEV;

	if (brightness < 0)
		brightness = 0;
	if (brightness > 2 && brightness < 6)
		brightness = 6;

	mutex_lock(&lm3697->lock);
	lm3697->brightness = brightness;
	/* While the display is off, keep the level for when it turns on */
	ret = lm3697->blanked ? 0 : __lm3697_set_brightness(lm3697, brightness);
#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	if (!ret && !lm3697->blanked && brightness && !lm3697->logged_nonzero_request) {
		lm3697->logged_nonzero_request = true;
		j19_log_pins(lm3697, "first nonzero brightness write");
	}
#endif
	if (lm3697->logged_requests++ < 8) {
		dev_info(lm3697->dev, "brightness request=%d div=%d result=%d deferred=%d\n",
			 brightness, div, ret, lm3697->blanked);
		lm3697_log_state(lm3697, "brightness");
	} else if (ret) {
		dev_err_ratelimited(lm3697->dev, "brightness request=%d failed: %d\n",
				    brightness, ret);
	}
	mutex_unlock(&lm3697->lock);

	return ret;
}
EXPORT_SYMBOL_GPL(lm3697_set_brightness);

#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
/* Xiaomi's thermal policy writes an allowed brightness percentage. */
static int j19_bl_get_max(struct thermal_cooling_device *cdev, unsigned long *state)
{
	*state = 100;
	return 0;
}

static int j19_bl_get_limit(struct thermal_cooling_device *cdev, unsigned long *state)
{
	struct lm3697 *chip = cdev->devdata;
	int ret;

	mutex_lock(&chip->lock);
	*state = chip->limit_pct;
	ret = chip->limit_error;
	mutex_unlock(&chip->lock);
	return ret;
}

static int j19_bl_apply_limit(struct lm3697 *chip, unsigned int request)
{
	unsigned int enabled, lsb, msb;
	unsigned int applied = chip->blanked ? 0 :
		min(request, LM3697_MAX_BRT * chip->limit_pct / 100);
	u16 code = lm3697_brightness_lut[applied];
	int ret;

	ret = __lm3697_set_brightness(chip, applied);
	if (!ret)
		ret = regmap_read(chip->regmap, LM3697_REG_ENABLE, &enabled);
	if (!ret && enabled != (applied ? LM3697_ENABLE_ON : LM3697_ENABLE_OFF))
		ret = -EIO;
	if (!ret)
		ret = regmap_read(chip->regmap, LM3697_REG_BRIGHTNESS_LSB, &lsb);
	if (!ret && (lsb & LM3697_BANK_LSB_MASK) != (code & LM3697_BANK_LSB_MASK))
		ret = -EIO;
	if (!ret)
		ret = regmap_read(chip->regmap, LM3697_REG_BRIGHTNESS_MSB, &msb);
	if (!ret && msb != (code >> 3))
		ret = -EIO;
	return ret;
}

static int j19_bl_set_limit(struct thermal_cooling_device *cdev, unsigned long state)
{
	struct lm3697 *chip = cdev->devdata;
	unsigned int old;
	int ret = 0;

	if (state > 100)
		return -EINVAL;

	mutex_lock(&chip->lock);
	old = chip->limit_pct;
	if (state == old && state && !chip->limit_error)
		goto out;
	chip->limit_pct = state;
	/* Never wake the panel to update the cap. Zero always disables bank B. */
	if (!chip->blanked || !state || chip->limit_error)
		ret = j19_bl_apply_limit(chip, chip->brightness);
	if (ret) {
		int off;

		/* Keep the tighter limit for subsequent requests and try bank off. */
		chip->limit_pct = min(chip->limit_pct, old);
		off = regmap_write(chip->regmap, LM3697_REG_ENABLE, LM3697_ENABLE_OFF);
		dev_err_ratelimited(chip->dev, "backlight cap failed %d, bank off result %d\n",
				    ret, off);
	}
	chip->limit_error = ret;
	dev_info_ratelimited(chip->dev, "J19 backlight cap=%lu request=%u blanked=%d ret=%d\n",
			     state, chip->brightness, chip->blanked, ret);
out:
	mutex_unlock(&chip->lock);
	return ret;
}

static const struct thermal_cooling_device_ops j19_bl_ops = {
	.get_max_state = j19_bl_get_max,
	.get_cur_state = j19_bl_get_limit,
	.set_cur_state = j19_bl_set_limit,
};

#endif

/*
 * The level is set through lm3697_set_brightness() by leds-mtk-disp, which
 * stops calling it once the display is off; in charger mode nothing ever
 * sets it to 0. Turn the backlight off with the display and restore the
 * level when the display is turned back on.
 */
static int lm3697_disp_notify(struct notifier_block *nb, unsigned long event,
			      void *data)
{
	struct lm3697 *lm3697 = container_of(nb, struct lm3697, disp_nb);
	int *blank = data;
	int ret;

	if (!blank)
		return NOTIFY_DONE;

	mutex_lock(&lm3697->lock);
	if (event == MTK_DISP_EARLY_EVENT_BLANK &&
	    *blank == MTK_DISP_BLANK_POWERDOWN && !lm3697->blanked) {
		lm3697->blanked = true;
		ret = __lm3697_set_brightness(lm3697, 0);
		dev_info(lm3697->dev, "display powerdown: brightness0 result=%d\n", ret);
		lm3697_log_state(lm3697, "powerdown");
	} else if (event == MTK_DISP_EVENT_BLANK &&
		   *blank == MTK_DISP_BLANK_UNBLANK && lm3697->blanked) {
		lm3697->blanked = false;
		ret = __lm3697_set_brightness(lm3697, lm3697->brightness);
		dev_info(lm3697->dev, "display unblank: restore%u result=%d\n",
			 lm3697->brightness, ret);
		lm3697_log_state(lm3697, "unblank");
	}
	mutex_unlock(&lm3697->lock);

	return NOTIFY_DONE;
}

static int lm3697_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct lm3697 *lm3697;
	int ret;
	int enable_direction = -1, enable_level = 0;

#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	int bklic = get_bklic();
	unsigned int chip_id;

	/* Preserve known non-TI identities and missing/malformed LK metadata. */
	if (bklic != 0 && bklic != 1)
		return -ENODEV;
#endif
	lm3697 = devm_kzalloc(dev, sizeof(*lm3697), GFP_KERNEL);
	if (!lm3697)
		return -ENOMEM;

	lm3697->dev = dev;
	mutex_init(&lm3697->lock);
	lm3697->regmap = devm_regmap_init_i2c(client, &lm3697_regmap_config);
	if (IS_ERR(lm3697->regmap))
		return dev_err_probe(dev, PTR_ERR(lm3697->regmap),
				     "failed to initialise regmap\n");

	/*
	 * HWEN is a prerequisite for register access, not evidence of chip ID.
	 * Match the exact Lancelot LK and 4.19 GPIO160 high + 1ms sequence.
	 * Capture direction and sampled pin level for failure unwind.
	 */
	lm3697->enable_gpio = devm_gpiod_get_optional(dev, "enable", GPIOD_ASIS);
	if (IS_ERR(lm3697->enable_gpio))
		return dev_err_probe(dev, PTR_ERR(lm3697->enable_gpio),
				     "failed to get enable gpio\n");
#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	if (!lm3697->enable_gpio || client->addr != 0x36)
		return dev_err_probe(dev, -EINVAL, "missing Lancelot HWEN/address contract\n");
#endif
	if (lm3697->enable_gpio) {
		enable_direction = gpiod_get_direction(lm3697->enable_gpio);
		if (enable_direction < 0)
			return dev_err_probe(dev, enable_direction, "cannot read HWEN direction\n");
		enable_level = gpiod_get_value_cansleep(lm3697->enable_gpio);
		if (enable_level < 0)
			return dev_err_probe(dev, enable_level, "cannot read HWEN level\n");
		dev_info(dev, "HWEN before admission: %s sampled level %d; enabling for identity\n",
			 enable_direction ? "input" : "output", enable_level);
		ret = gpiod_direction_output(lm3697->enable_gpio, 1);
		if (ret)
			return dev_err_probe(dev, ret, "failed to assert HWEN\n");
		usleep_range(1000, 1500);
	}

#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	/* No controller configuration or brightness writes before real TI ID 1. */
	ret = regmap_read(lm3697->regmap, 0, &chip_id);
	if (ret) {
		dev_err_probe(dev, ret, "LK bklic=%d; identity unreadable after HWEN\n", bklic);
		goto restore_enable;
	}
	if (chip_id != 1) {
		ret = -ENODEV;
		dev_err_probe(dev, ret, "LK bklic=%d; refusing register-0 identity 0x%02x\n",
			      bklic, chip_id);
		goto restore_enable;
	}
	dev_info(dev, "LK bklic=%d; measured TI identity 0x%02x after HWEN (prior %s level %d)\n",
		 bklic, chip_id, enable_direction ? "input" : "output", enable_level);
#endif

	ret = regmap_multi_reg_write(lm3697->regmap, lm3697_init_seq,
				     ARRAY_SIZE(lm3697_init_seq));
	if (ret) {
		dev_err_probe(dev, ret, "failed to initialise controller\n");
		goto restore_enable;
	}

#if !IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	lm3697->brightness = LM3697_MAX_BRT;
#endif
	lm3697->limit_pct = 100;
	lm3697_log_state(lm3697, "initialized");
#if IS_ENABLED(CONFIG_MATCH_XIAOMI_LANCELOT)
	j19_log_pins(lm3697, "initialized");
	ret = j19_bl_apply_limit(lm3697, 0);
	if (ret) {
		dev_err_probe(dev, ret, "cannot verify initial bank-off state\n");
		goto restore_enable;
	}
	lm3697->cooler = thermal_cooling_device_register("mtk-cl-backlight", lm3697,
						       &j19_bl_ops);
	if (IS_ERR(lm3697->cooler)) {
		ret = PTR_ERR(lm3697->cooler);
		dev_err_probe(dev, ret, "cannot register mtk-cl-backlight\n");
		goto restore_enable;
	}
	dev_info(dev, "mtk-cl-backlight registered, 0..100 percent\n");
#endif

	i2c_set_clientdata(client, lm3697);
	WRITE_ONCE(lm3697_chip, lm3697);

	lm3697->disp_nb.notifier_call = lm3697_disp_notify;
	ret = mtk_disp_notifier_register("lm3697", &lm3697->disp_nb);
	if (ret)
		dev_warn(dev, "failed to register display notifier: %d\n", ret);
	dev_info(dev, "LM3697 backlight ready (current register 0x%x)\n",
		 LM3697_CURRENT_DEFAULT);

	return 0;

restore_enable:
	if (lm3697->enable_gpio) {
		int restore_ret;

		if (enable_direction)
			restore_ret = gpiod_direction_input(lm3697->enable_gpio);
		else
			restore_ret = gpiod_direction_output(lm3697->enable_gpio, enable_level);
		if (restore_ret)
			dev_err(dev, "failed to restore prior HWEN state: %d\n", restore_ret);
	}
	return ret;
}

static void lm3697_remove(struct i2c_client *client)
{
	struct lm3697 *lm3697 = i2c_get_clientdata(client);

	mtk_disp_notifier_unregister(&lm3697->disp_nb);
	if (lm3697->cooler)
		thermal_cooling_device_unregister(lm3697->cooler);
	if (READ_ONCE(lm3697_chip) == lm3697)
		WRITE_ONCE(lm3697_chip, NULL);

	mutex_lock(&lm3697->lock);
	__lm3697_set_brightness(lm3697, 0);
	mutex_unlock(&lm3697->lock);
}

static const struct of_device_id lm3697_of_match[] = {
	{ .compatible = "ti,lm3697" },
	{ }
};
MODULE_DEVICE_TABLE(of, lm3697_of_match);

static const struct i2c_device_id lm3697_id[] = {
	{ "lm3697" },
	{ }
};
MODULE_DEVICE_TABLE(i2c, lm3697_id);

static struct i2c_driver lm3697_driver = {
	.driver = {
		.name = "lm3697-backlight",
		.of_match_table = lm3697_of_match,
	},
	.probe = lm3697_probe,
	.remove = lm3697_remove,
	.id_table = lm3697_id,
};
module_i2c_driver(lm3697_driver);

MODULE_DESCRIPTION("TI LM3697 backlight driver for Xiaomi Selene");
MODULE_LICENSE("GPL");
