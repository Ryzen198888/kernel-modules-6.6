// SPDX-License-Identifier: GPL-2.0-only
/*
 * Copyright (C) 2015 MediaTek Inc.
 * Copyright (C) 2021 XiaoMi, Inc.
 * J19 LCM command/timing data translated to the MT6768 DRM panel API.
 * Original: drivers/misc/mediatek/lcm/{nt36672A,nt36672D,ft8719}*_j19.
 * Loader identity is mandatory: no generic NT36672/FT8719 fallback.
 */
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/lockdep.h>
#include <linux/lancelot_j19_touch.h>
#include <linux/xiaomi_lcm.h>
#include <drm/drm_connector.h>
#include <drm/drm_mipi_dsi.h>
#include <drm/drm_modes.h>
#include <drm/drm_panel.h>
#include "../mediatek/mediatek_v2/mtk_panel_ext.h"
#include "../../../oem/misc.h"
#include "../../../video/backlight/lm3697.h"
#include "../../../video/backlight/ktd3136.h"

#define REGFLAG_DELAY 0xfffc
struct j19_cmd {
	u16 cmd;
	u8 count;
	u8 data[64];
};
struct j19_variant {
	const char *name;
	struct drm_display_mode mode;
	const struct j19_cmd *init, *sleep;
	size_t init_count, sleep_count;
	bool focaltech;
};

static const struct j19_cmd j19_0_init[] = {


	{0xFF, 1, {0x23} },
	{0xFB, 1, {0x01} },
	{0x00, 1, {0x60} },
	{0xFF, 1, {0x10} },
	{0x35, 1, {0x00} },
	{0x51, 2, {0x07, 0xFF} },
	{0x53, 1, {0x2C} },
	{0x55, 1, {0x01} },
	{0x11, 0, {} },
	{REGFLAG_DELAY, 120, {} },
	{0x29, 0, {} },
	{REGFLAG_DELAY, 20, {} }

};

static const struct j19_cmd j19_0_sleep[] = {
	{0x28, 0, {} },
	{REGFLAG_DELAY, 20, {} },
	{0x10, 0, {} },
	{REGFLAG_DELAY, 120, {} }
};

static const struct j19_cmd j19_1_init[] = {


	{0xFF, 1, {0x23} },
	{0xFB, 1, {0x01} },
	{0x00, 1, {0x60} },
	{0xFF, 1, {0x10} },
	{0x35, 1, {0x00} },
	{0x51, 2, {0x07, 0xFF} },
	{0x53, 1, {0x2C} },
	{0x55, 1, {0x01} },
	{0x11, 0, {} },
	{REGFLAG_DELAY, 120, {} },
	{0x29, 0, {} },
	{REGFLAG_DELAY, 20, {} }

};

static const struct j19_cmd j19_1_sleep[] = {
	{0x28, 0, {} },
	{REGFLAG_DELAY, 20, {} },
	{0x10, 0, {} },
	{REGFLAG_DELAY, 120, {} }
};

static const struct j19_cmd j19_2_init[] = {
	{0xFF, 1, {0x23} },
	{0xFB, 1, {0x01} },
	{0x00, 1, {0x60} },
	{0xFF, 1, {0xF0} },
	{0xFB, 1, {0x01} },
	{0xD2, 1, {0x52} },
	{0xFF, 1, {0x10} },
	{0xFB, 1, {0x01} },
	{0xB0, 1, {0x00} },
	{0xC0, 1, {0x00} },
	{0x35, 1, {0x00} },
	{0x51, 2, {0x07,0x0FF} },
	{0x53, 1, {0x2C} },
	{0x55, 1, {0x01} },
	{0x11, 0, {} },
	{REGFLAG_DELAY, 120, {} },
	{0x29, 0, {} },
	{REGFLAG_DELAY, 20, {} }
};

static const struct j19_cmd j19_2_sleep[] = {
	{0x28, 0, {} },
	{REGFLAG_DELAY, 20, {} },
	{0x10, 0, {} },
	{REGFLAG_DELAY, 120, {} }
};

static const struct j19_cmd j19_3_init[] = {
	{0x00, 1, {0x00} },
	{0xFF, 3, {0x87, 0x19, 0x01} },
	{0x00, 1, {0x80} },
	{0xFF, 2, {0x87, 0x19} },
	{0x00, 1, {0x89} },
	{0xF5, 1, {0x0D} },
	{0x00, 1, {0x96} },
	{0xF5, 1, {0x0D} },
	{0x00, 1, {0x00} },
	{0xFF, 3, {0x00, 0x00, 0x00} },
	{0x00, 1, {0x80} },
	{0xFF, 2, {0x00, 0x00} },
	{0xFF, 1, {0x10} },
	{0x35, 1, {0x00} },
	{0x51, 1, {0xFF} },
	{0x53, 1, {0x24} },
	{0x55, 1, {0x00} },
	{0x11, 0, {} },
	{REGFLAG_DELAY, 120, {} },
	{0x29, 0, {} },
	{REGFLAG_DELAY, 20, {} }
};

static const struct j19_cmd j19_3_sleep[] = {
	{0x28, 0, {} },
	{REGFLAG_DELAY, 20, {} },
	{0x10, 0, {} },
	{REGFLAG_DELAY, 140, {} },
	{0x00, 1, {0x00} },
	{0xF7, 4, {0x5A, 0xA5, 0x95, 0x27} }
};

#define J19_MODE(hfp, hsa, hbp, vfp, vsa, vbp) { \
	.clock = (60 * (1080 + hfp + hsa + hbp) * \
		  (2340 + vfp + vsa + vbp) + 500) / 1000, \
	.hdisplay = 1080, .hsync_start = 1080 + hfp, \
	.hsync_end = 1080 + hfp + hsa, .htotal = 1080 + hfp + hsa + hbp, \
	.vdisplay = 2340, .vsync_start = 2340 + vfp, \
	.vsync_end = 2340 + vfp + vsa, .vtotal = 2340 + vfp + vsa + vbp, \
}
static const struct j19_variant variants[] = {
	{ .name = "nt36672A_fhdp_dsi_vdo_tianma_j19_lcm_drv",
	  .mode = J19_MODE(60,8,60,10,2,8),
	  .init = j19_0_init, .init_count = ARRAY_SIZE(j19_0_init),
	  .sleep = j19_0_sleep, .sleep_count = ARRAY_SIZE(j19_0_sleep),
	  .focaltech = false },
	{ .name = "nt36672A_fhdp_dsi_vdo_dijing_j19_lcm_drv",
	  .mode = J19_MODE(60,8,60,18,2,15),
	  .init = j19_1_init, .init_count = ARRAY_SIZE(j19_1_init),
	  .sleep = j19_1_sleep, .sleep_count = ARRAY_SIZE(j19_1_sleep),
	  .focaltech = false },
	{ .name = "nt36672D_fhdp_dsi_vdo_dijing_j19_lcm_drv",
	  .mode = J19_MODE(60,8,60,18,2,15),
	  .init = j19_2_init, .init_count = ARRAY_SIZE(j19_2_init),
	  .sleep = j19_2_sleep, .sleep_count = ARRAY_SIZE(j19_2_sleep),
	  .focaltech = false },
	{ .name = "ft8719_fhdp_dsi_vdo_huaxing_j19_lcm_drv",
	  .mode = J19_MODE(45,4,20,112,4,26),
	  .init = j19_3_init, .init_count = ARRAY_SIZE(j19_3_init),
	  .sleep = j19_3_sleep, .sleep_count = ARRAY_SIZE(j19_3_sleep),
	  .focaltech = true },
};

struct j19_panel {
	struct drm_panel panel;
	struct mipi_dsi_device *dsi;
	struct gpio_desc *reset, *positive, *negative;
	const struct j19_variant *variant;
	bool prepared;
	/* LK handoff is prepared, but is not a measured Linux power cycle. */
	bool normal_ready;
	int error;
};

static void j19_gpio(struct j19_panel *ctx, struct gpio_desc *gpio, int value)
{
	int ret = gpiod_direction_output(gpio, value);

	if (ret && !ctx->error)
		ctx->error = ret;
}

static struct j19_panel *to_j19(struct drm_panel *panel)
{
	return container_of(panel, struct j19_panel, panel);
}

static void j19_commands(struct j19_panel *ctx, const struct j19_cmd *cmds,
			 size_t count)
{
	size_t i;

	for (i = 0; i < count && !ctx->error; i++) {
		u8 data[65];
		ssize_t ret;

		if (cmds[i].cmd == REGFLAG_DELAY) {
			msleep(cmds[i].count);
			continue;
		}
		data[0] = cmds[i].cmd;
		memcpy(data + 1, cmds[i].data, cmds[i].count);
		/* LCM dsi_set_cmdq_V22 sends DCS for vendor commands too. */
		ret = mipi_dsi_dcs_write_buffer(ctx->dsi, data, cmds[i].count + 1);
		if (ret < 0)
			ctx->error = ret;
	}
}

static void j19_power_off(struct j19_panel *ctx)
{
	j19_gpio(ctx, ctx->negative, 0);
	msleep(2);
	j19_gpio(ctx, ctx->positive, 0);
	msleep(ctx->variant->focaltech ? 1 : 5);
}

static int j19_unprepare(struct drm_panel *panel)
{
	struct j19_panel *ctx = to_j19(panel);
	int ret;

	/* drm_panel_unprepare() has already quiesced panel followers. */
	ctx->normal_ready = false;
	if (!ctx->prepared)
		return 0;
	ctx->error = 0;
	j19_commands(ctx, ctx->variant->sleep, ctx->variant->sleep_count);
	j19_power_off(ctx);
	ret = ctx->error;
	ctx->prepared = false;
	ctx->error = 0;
	return ret;
}

static int j19_prepare(struct drm_panel *panel)
{
	struct j19_panel *ctx = to_j19(panel);
	int ret;

	if (ctx->prepared)
		return 0;
	ctx->normal_ready = false;
	ctx->error = 0;
	/* Original resume_power + resume sequence; LK supplied the first frame. */
	j19_gpio(ctx, ctx->positive, 1);
	if (ctx->error)
		goto fail;
	msleep(ctx->variant->focaltech ? 5 : 3);
	j19_gpio(ctx, ctx->negative, 1);
	if (ctx->error)
		goto fail;
	msleep(5);
	j19_gpio(ctx, ctx->reset, 0);
	if (ctx->error)
		goto fail;
	msleep(ctx->variant->focaltech ? 1 : 10);
	j19_gpio(ctx, ctx->reset, 1);
	if (ctx->error)
		goto fail;
	msleep(15);
	j19_commands(ctx, ctx->variant->init, ctx->variant->init_count);
	if (ctx->error)
		goto fail;
	ctx->prepared = true;
	ctx->normal_ready = true;
	dev_info(&ctx->dsi->dev,
		 "J19 normal prepare %s completed with no GPIO or DCS API errors\n",
		 ctx->variant->name);
	return 0;
fail:
	ret = ctx->error;
	j19_power_off(ctx);
	ctx->error = 0;
	return ret;
}

static int j19_get_modes(struct drm_panel *panel, struct drm_connector *connector)
{
	struct j19_panel *ctx = to_j19(panel);
	struct drm_display_mode *mode;

	mode = drm_mode_duplicate(connector->dev, &ctx->variant->mode);
	if (!mode)
		return -ENOMEM;
	drm_mode_set_name(mode);
	mode->type = DRM_MODE_TYPE_DRIVER | DRM_MODE_TYPE_PREFERRED;
	drm_mode_probed_add(connector, mode);
	connector->display_info.width_mm = 69;
	connector->display_info.height_mm = 150;
	return 1;
}

static const struct drm_panel_funcs j19_panel_funcs = {
	.prepare = j19_prepare,
	.unprepare = j19_unprepare,
	.get_modes = j19_get_modes,
};

/* Called by a J19 follower while the panel core serializes its lifetime. */
bool lancelot_j19_touch_ready(struct drm_panel *panel)
{
	if (!panel || panel->funcs != &j19_panel_funcs)
		return false;
	lockdep_assert_held(&panel->follower_lock);
	return to_j19(panel)->normal_ready;
}
EXPORT_SYMBOL_GPL(lancelot_j19_touch_ready);

static int j19_backlight(void *dsi, dcs_write_gce cb, void *handle,
			 unsigned int level)
{
	int bklic = get_bklic();

#if IS_ENABLED(CONFIG_BACKLIGHT_LM3697)
	/*
	 * For LK bklic=0 the LM3697 provider performs a real register-0
	 * identity read before enabling or configuring hardware. It publishes
	 * readiness only after that verified probe succeeds; an unavailable
	 * or non-TI controller still returns -ENODEV here.
	 */
	if (bklic == 1 || bklic == 0)
		return lm3697_set_brightness(level, 1);
#endif
#if IS_ENABLED(CONFIG_BACKLIGHT_KTD3136)
	if (bklic == 24)
		return ktd3137_brightness_set(level, 1);
#endif
	return -ENODEV;
}

static int j19_reset(struct drm_panel *panel, int on)
{
	struct j19_panel *ctx = to_j19(panel);
	struct drm_panel_follower *follower;
	int ret;

	/* LCM_RESET debug commands bypass drm_panel_unprepare(). Serialize
	 * them with initial firmware upload and quiesce followers before the
	 * reset-low edge. Reset-high alone is not a successful prepare.
	 */
	mutex_lock(&panel->follower_lock);
	if (!on && ctx->normal_ready) {
		list_for_each_entry(follower, &panel->followers, list) {
			ret = follower->funcs->panel_unpreparing(follower);
			if (ret < 0)
				dev_warn(panel->dev, "%ps failed before reset: %d\n",
					 follower->funcs->panel_unpreparing, ret);
		}
		ctx->normal_ready = false;
	}
	ret = gpiod_direction_output(ctx->reset, on);
	mutex_unlock(&panel->follower_lock);
	return ret;
}

static struct mtk_panel_params j19_ext_params = {
	.pll_clk = 550,
	.data_rate = 1100,
	.physical_width_um = 69498,
	.physical_height_um = 150579,
	.ssc_enable = 0,
	.cust_esd_check = 1,
	.esd_check_enable = 1,
	.lcm_esd_check_table[0] = { .cmd = 0x0a, .count = 1, .para_list = { 0x9c } },
};

static struct mtk_panel_funcs j19_ext_funcs = {
	.reset = j19_reset,
	.set_backlight_cmdq = j19_backlight,
};

static int j19_probe(struct mipi_dsi_device *dsi)
{
	struct j19_panel *ctx;
	char name[128];
	const struct j19_variant *variant = NULL;
	int i, ret;

	if (xiaomi_lcm_name(name, sizeof(name)))
		return dev_err_probe(&dsi->dev, -ENODEV, "missing LK panel identity\n");
	for (i = 0; i < ARRAY_SIZE(variants); i++) {
		if (!strcmp(name, variants[i].name)) {
			variant = &variants[i];
			break;
		}
	}
	if (!variant)
		return dev_err_probe(&dsi->dev, -ENODEV, "unsupported LK panel %s\n", name);
	ctx = devm_kzalloc(&dsi->dev, sizeof(*ctx), GFP_KERNEL);
	if (!ctx)
		return -ENOMEM;
	ctx->dsi = dsi;
	ctx->variant = variant;
	/* Preserve LK levels without driving both bias rails at probe time. */
	ctx->reset = devm_gpiod_get(&dsi->dev, "reset", GPIOD_ASIS);
	if (IS_ERR(ctx->reset))
		return dev_err_probe(&dsi->dev, PTR_ERR(ctx->reset), "reset GPIO\n");
	ctx->positive = devm_gpiod_get_index(&dsi->dev, "bias", 0, GPIOD_ASIS);
	if (IS_ERR(ctx->positive))
		return dev_err_probe(&dsi->dev, PTR_ERR(ctx->positive), "positive bias GPIO\n");
	ctx->negative = devm_gpiod_get_index(&dsi->dev, "bias", 1, GPIOD_ASIS);
	if (IS_ERR(ctx->negative))
		return dev_err_probe(&dsi->dev, PTR_ERR(ctx->negative), "negative bias GPIO\n");
	dsi->lanes = 4;
	dsi->format = MIPI_DSI_FMT_RGB888;
	dsi->mode_flags = MIPI_DSI_MODE_VIDEO | MIPI_DSI_MODE_VIDEO_SYNC_PULSE;
	mipi_dsi_set_drvdata(dsi, ctx);
	ctx->prepared = true;
	ctx->normal_ready = false;
	drm_panel_init(&ctx->panel, &dsi->dev, &j19_panel_funcs, DRM_MODE_CONNECTOR_DSI);
	drm_panel_add(&ctx->panel);
	ret = mipi_dsi_attach(dsi);
	if (ret)
		goto remove_panel;
	ret = mtk_panel_ext_create(&dsi->dev, &j19_ext_params, &j19_ext_funcs, &ctx->panel);
	if (ret)
		goto detach;
	dev_info(&dsi->dev, "J19 panel %s (LK handoff)\n", variant->name);
	return 0;
detach:
	mipi_dsi_detach(dsi);
remove_panel:
	drm_panel_remove(&ctx->panel);
	return ret;
}

static void j19_remove(struct mipi_dsi_device *dsi)
{
	struct j19_panel *ctx = mipi_dsi_get_drvdata(dsi);
	struct mtk_panel_ctx *ext = find_panel_ctx(&ctx->panel);

	/* Device links remove touch consumers before supplier unbind. */
	mutex_lock(&ctx->panel.follower_lock);
	ctx->normal_ready = false;
	mutex_unlock(&ctx->panel.follower_lock);
	mipi_dsi_detach(dsi);
	drm_panel_remove(&ctx->panel);
	if (ext) {
		mtk_panel_detach(ext);
		mtk_panel_remove(ext);
	}
}

static const struct of_device_id j19_of_match[] = {
	{ .compatible = "xiaomi,lancelot-j19-panel" },
	{ }
};
MODULE_DEVICE_TABLE(of, j19_of_match);
static struct mipi_dsi_driver j19_driver = {
	.probe = j19_probe,
	.remove = j19_remove,
	.driver = { .name = "panel-xiaomi-lancelot-j19", .of_match_table = j19_of_match },
};
module_mipi_dsi_driver(j19_driver);
MODULE_DESCRIPTION("Xiaomi Lancelot J19 DRM panel variants");
MODULE_LICENSE("GPL");
