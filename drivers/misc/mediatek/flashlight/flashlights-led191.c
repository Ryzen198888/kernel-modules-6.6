// SPDX-License-Identifier: GPL-2.0
/*
 * Copyright (c) 2019 MediaTek Inc.
 *
 * Lancelot LED191. The two camera IDs share one enable line. This board's
 * 4.19 driver never drives HWSEL high and its duty-count ioctl is absent.
 * Use the two proven electrical states only. No continuous flash request.
 */
#include <linux/gpio/consumer.h>
#include <linux/hrtimer.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/power_supply.h>
#include <linux/workqueue.h>
#include "flashlight-core.h"

#define LED191_TIMEOUT_MS 100
#define LED191_MAX_DURATION_MS LED191_TIMEOUT_MS
#define LED191_CHANNELS 2

struct led191 {
	struct gpio_desc *en;
	struct gpio_desc *sel;
	struct flashlight_device_id id[LED191_CHANNELS];
	struct thermal_cooling_device *cooler;
	struct hrtimer cutoff;
	struct work_struct finish;
	unsigned int timeout;
	unsigned long cap;
	bool active;
	bool stopped;
	int fault;
};

/* The MTK callback API has no private pointer. Only this board may bind. */
static DEFINE_MUTEX(led191_lock);
static struct led191 *led191_chip;

static int led191_drive(struct gpio_desc *gpio, int level)
{
	int value;

	gpiod_set_value(gpio, level);
	value = gpiod_get_value(gpio);
	return value < 0 ? value : value == level ? 0 : -EIO;
}

/* All non-timer callers hold led191_lock. A running timer never takes it. */
static int led191_off(struct led191 *chip)
{
	int ret;

	hrtimer_cancel(&chip->cutoff);
	ret = led191_drive(chip->en, 0);
	if (ret)
		ret = led191_drive(chip->en, 0);
	if (!ret)
		ret = led191_drive(chip->sel, 0);
	chip->fault = ret;
	if (ret) {
		pr_err_ratelimited("LED191 off readback failed %d\n", ret);
		return ret;
	}
	if (chip->active) {
		flashlight_kicker_pbm(false);
		chip->active = false;
	}
	return 0;
}

static enum hrtimer_restart led191_timeout(struct hrtimer *timer)
{
	struct led191 *chip = container_of(timer, struct led191, cutoff);

	/* Only the non-sleeping SoC controller is admitted at probe. */
	gpiod_set_value(chip->en, 0);
	schedule_work(&chip->finish);
	return HRTIMER_NORESTART;
}

static void led191_finish(struct work_struct *work)
{
	struct led191 *chip = container_of(work, struct led191, finish);

	mutex_lock(&led191_lock);
	if (chip->active && !hrtimer_active(&chip->cutoff))
		led191_off(chip);
	mutex_unlock(&led191_lock);
}

static int led191_power_ok(void)
{
	struct power_supply *psy;
	union power_supply_propval soc, temp;
	int ret;

	psy = power_supply_get_by_name("battery");
	if (!psy)
		return -ENODEV;
	ret = power_supply_get_property(psy, POWER_SUPPLY_PROP_CAPACITY, &soc);
	/* LC39's single-cell battery supply requests a fresh gauge sample. */
	if (!ret)
		ret = power_supply_get_property(psy, POWER_SUPPLY_PROP_TEMP, &temp);
	power_supply_put(psy);
	if (ret)
		return ret;
	if (soc.intval <= 15 || soc.intval > 100 ||
	    temp.intval < 0 || temp.intval >= 450 || flashlight_pt_is_low())
		return -EAGAIN;
	return 0;
}

static int led191_on(struct led191 *chip, unsigned int ms)
{
	int ret;

	if (!chip->cap || chip->fault || chip->stopped || !ms || ms > LED191_MAX_DURATION_MS)
		return -EPERM;
	if (chip->active)
		return -EBUSY;
	ret = led191_power_ok();
	if (ret)
		return ret;
	ret = led191_drive(chip->sel, 0);
	if (ret)
		return ret;
	flashlight_kicker_pbm(true);
	chip->active = true;
	ret = led191_drive(chip->en, 1);
	hrtimer_start(&chip->cutoff, ms_to_ktime(ms), HRTIMER_MODE_REL);
	if (ret)
		led191_off(chip);
	return ret;
}

static int led191_get_max(struct thermal_cooling_device *cdev, unsigned long *state)
{
	*state = 1;
	return 0;
}

static int led191_get_limit(struct thermal_cooling_device *cdev, unsigned long *state)
{
	struct led191 *chip = cdev->devdata;
	int ret;

	mutex_lock(&led191_lock);
	*state = chip->cap;
	ret = chip->fault;
	mutex_unlock(&led191_lock);
	return ret;
}

/* Xiaomi cooler levels are permitted duty, not a command to emit light. */
static int led191_set_limit(struct thermal_cooling_device *cdev, unsigned long state)
{
	struct led191 *chip = cdev->devdata;
	int ret = 0;

	if (state > 1)
		return -EINVAL;
	mutex_lock(&led191_lock);
	if (!state || chip->fault)
		ret = led191_off(chip);
	chip->cap = ret ? 0 : state;
	mutex_unlock(&led191_lock);
	pr_info_ratelimited("LED191 duty cap=%lu ret=%d\n", state, ret);
	return ret;
}

static const struct thermal_cooling_device_ops led191_cooling = {
	.get_max_state = led191_get_max,
	.get_cur_state = led191_get_limit,
	.set_cur_state = led191_set_limit,
};

static int led191_open(void)
{
	return 0;
}

static int led191_release(void)
{
	int ret;

	mutex_lock(&led191_lock);
	ret = led191_chip ? led191_off(led191_chip) : -ENODEV;
	mutex_unlock(&led191_lock);
	return ret;
}

static int led191_set_driver(int set)
{
	return set ? 0 : led191_release();
}

static int led191_ioctl(unsigned int cmd, unsigned long arg)
{
	struct flashlight_dev_arg *req = (void *)arg;
	struct led191 *chip;
	int ret = 0;

	mutex_lock(&led191_lock);
	chip = led191_chip;
	if (!chip || !req || req->channel < 0 || req->channel >= LED191_CHANNELS) {
		ret = -ENODEV;
		goto out;
	}
	switch (cmd) {
	case FLASH_IOC_SET_TIME_OUT_TIME_MS:
		if (req->arg <= 0 || req->arg > LED191_MAX_DURATION_MS)
			ret = -ERANGE;
		else
			chip->timeout = req->arg;
		break;
	case FLASH_IOC_SET_DUTY:
		/* Both original selectors drive the same GPIO pair on this board. */
		if (req->arg != 0)
			ret = -EINVAL;
		break;
	case FLASH_IOC_GET_DUTY_NUMBER:
		req->arg = 1;
		break;
	case FLASH_IOC_SET_ONOFF:
		if (req->arg == 1)
			ret = led191_on(chip, chip->timeout);
		else
			ret = led191_off(chip);
		break;
	default:
		ret = -ENOTTY;
	}
out:
	mutex_unlock(&led191_lock);
	return ret;
}

static ssize_t led191_strobe_store(struct flashlight_arg req)
{
	int ret;

	if (req.level != 0 || req.dur <= 0 || req.dur > LED191_MAX_DURATION_MS)
		return -EINVAL;
	mutex_lock(&led191_lock);
	ret = led191_chip ? led191_on(led191_chip, req.dur) : -ENODEV;
	mutex_unlock(&led191_lock);
	return ret;
}

static struct flashlight_operations led191_ops = {
	.flashlight_open = led191_open,
	.flashlight_release = led191_release,
	.flashlight_ioctl = led191_ioctl,
	.flashlight_strobe_store = led191_strobe_store,
	.flashlight_set_driver = led191_set_driver,
};

static int led191_suspend(struct device *dev)
{
	struct led191 *chip = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&led191_lock);
	chip->stopped = true;
	ret = led191_off(chip);
	mutex_unlock(&led191_lock);
	cancel_work_sync(&chip->finish);
	return ret;
}

static int led191_resume(struct device *dev)
{
	struct led191 *chip = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&led191_lock);
	ret = led191_off(chip);
	chip->stopped = !!ret;
	mutex_unlock(&led191_lock);
	return ret;
}

static DEFINE_SIMPLE_DEV_PM_OPS(led191_pm_ops, led191_suspend, led191_resume);

static void led191_shutdown(struct platform_device *pdev)
{
	led191_suspend(&pdev->dev);
}

static void led191_unregister(struct platform_device *pdev, int count)
{
	struct led191 *chip = platform_get_drvdata(pdev);

	led191_shutdown(pdev);
	mutex_lock(&led191_lock);
	led191_chip = NULL;
	mutex_unlock(&led191_lock);
	while (count)
		flashlight_dev_unregister_by_device_id(&chip->id[--count]);
}

static int led191_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct led191 *chip;
	struct device_node *node;
	u32 ct;
	int i = 0, ret;

	chip = devm_kzalloc(dev, sizeof(*chip), GFP_KERNEL);
	if (!chip)
		return -ENOMEM;
	if (of_get_available_child_count(dev->of_node) != LED191_CHANNELS)
		return -EINVAL;
	for_each_available_child_of_node(dev->of_node, node) {
		struct flashlight_device_id *id;

		/* Applying a DT overlay can reverse the child iteration order. */
		if (of_property_read_u32(node, "ct", &ct) || ct >= LED191_CHANNELS) {
			of_node_put(node);
			return -EINVAL;
		}
		id = &chip->id[ct];
		if (id->name[0] || of_property_read_u32(node, "type", &id->type) || id->type ||
		    of_property_read_u32(node, "part", &id->part) || id->part) {
			of_node_put(node);
			return -EINVAL;
		}
		strscpy(id->name, "flashlights_led191", sizeof(id->name));
		id->ct = ct;
		id->channel = ct;
	}

	chip->en = devm_gpiod_get(dev, "enable", GPIOD_OUT_LOW);
	if (IS_ERR(chip->en))
		return dev_err_probe(dev, PTR_ERR(chip->en), "LED191 HWEN unavailable\n");
	chip->sel = devm_gpiod_get(dev, "select", GPIOD_OUT_LOW);
	if (IS_ERR(chip->sel))
		return dev_err_probe(dev, PTR_ERR(chip->sel), "LED191 HWSEL unavailable\n");
	if (gpiod_cansleep(chip->en) || gpiod_cansleep(chip->sel) ||
	    gpiod_get_direction(chip->en) || gpiod_get_direction(chip->sel) ||
	    gpiod_get_value(chip->en) || gpiod_get_value(chip->sel))
		return dev_err_probe(dev, -EIO, "LED191 GPIO off check failed\n");

	INIT_WORK(&chip->finish, led191_finish);
	hrtimer_init(&chip->cutoff, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	chip->cutoff.function = led191_timeout;
	chip->timeout = LED191_TIMEOUT_MS;
	chip->cap = 1;
	chip->stopped = true;
	platform_set_drvdata(pdev, chip);
	mutex_lock(&led191_lock);
	if (led191_chip) {
		mutex_unlock(&led191_lock);
		return -EBUSY;
	}
	led191_chip = chip;
	mutex_unlock(&led191_lock);

	for (i = 0; i < LED191_CHANNELS; i++) {
		ret = flashlight_dev_register_by_device_id(&chip->id[i], &led191_ops);
		if (ret)
			goto fail;
	}
	chip->cooler = thermal_cooling_device_register("mtk-cl-flashlight", chip,
						     &led191_cooling);
	if (IS_ERR(chip->cooler)) {
		ret = PTR_ERR(chip->cooler);
		goto fail;
	}
	mutex_lock(&led191_lock);
	chip->stopped = false;
	mutex_unlock(&led191_lock);
	dev_info(dev, "mtk-cl-flashlight registered, HWEN=0 HWSEL=0, 100 ms maximum\n");
	return 0;
fail:
	led191_unregister(pdev, i);
	return dev_err_probe(dev, ret, "LED191 registration failed\n");
}

static void led191_remove(struct platform_device *pdev)
{
	struct led191 *chip = platform_get_drvdata(pdev);

	thermal_cooling_device_unregister(chip->cooler);
	led191_unregister(pdev, LED191_CHANNELS);
}

static const struct of_device_id led191_of_match[] = {
	{ .compatible = "xiaomi,lancelot-led191" },
	{}
};
MODULE_DEVICE_TABLE(of, led191_of_match);

static struct platform_driver led191_platform_driver = {
	.probe = led191_probe,
	.remove_new = led191_remove,
	.shutdown = led191_shutdown,
	.driver = {
		.name = "flashlights_led191",
		.pm = pm_sleep_ptr(&led191_pm_ops),
		.of_match_table = led191_of_match,
	},
};
module_platform_driver(led191_platform_driver);

MODULE_DESCRIPTION("Lancelot shared LED191 flashlight with thermal duty limit");
MODULE_LICENSE("GPL");
