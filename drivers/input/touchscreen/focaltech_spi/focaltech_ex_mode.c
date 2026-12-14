/*
 *
 * FocalTech ftxxxx TouchScreen driver.
 *
 * Copyright (c) 2012-2020, Focaltech Ltd. All rights reserved.
 *
 * This software is licensed under the terms of the GNU General Public
 * License version 2, as published by the Free Software Foundation, and
 * may be copied, distributed, and modified under those terms.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 */

/*****************************************************************************
*
* File Name: focaltech_ex_mode.c
*
* Author: Focaltech Driver Team
*
* Created: 2016-08-31
*
* Abstract:
*
* Reference:
*
*****************************************************************************/

/*****************************************************************************
* 1.Included header files
*****************************************************************************/
#include <linux/power_supply.h>
#include "focaltech_core.h"

/*****************************************************************************
* 2.Private constant and macro definitions using #define
*****************************************************************************/

/*****************************************************************************
* 3.Private enumerations, structures and unions using typedef
*****************************************************************************/
enum _ex_mode {
	MODE_GLOVE = 0,
	MODE_COVER,
	MODE_CHARGER,
	MODE_EDGE,
};

/*****************************************************************************
* 4.Static variables
*****************************************************************************/

/*****************************************************************************
* 5.Global variable or extern global variabls/functions
*****************************************************************************/

/*****************************************************************************
* 6.Static function prototypes
*******************************************************************************/
static int fts_ex_mode_switch(enum _ex_mode mode, u8 value)
{
	int ret = 0;
	u8 m_val = 0;

	if (value)
		m_val = value;
	else
		m_val = 0x00;

	switch (mode) {
	case MODE_GLOVE:
		ret = fts_write_reg(FTS_REG_GLOVE_MODE_EN, m_val);
		if (ret < 0) {
			FTS_ERROR("MODE_GLOVE switch to %d fail", m_val);
		}
		break;
	case MODE_COVER:
		ret = fts_write_reg(FTS_REG_COVER_MODE_EN, m_val);
		if (ret < 0) {
			FTS_ERROR("MODE_COVER switch to %d fail", m_val);
		}
		break;
	case MODE_CHARGER:
		ret = fts_write_reg(FTS_REG_CHARGER_MODE_EN, m_val);
		if (ret < 0) {
			FTS_ERROR("MODE_CHARGER switch to %d fail", m_val);
		}
		break;
	case MODE_EDGE:
		ret = fts_write_reg(FTS_REG_EDGE_MODE_EN, m_val);
		if (ret < 0) {
			FTS_ERROR("MODE_EDGE switch to %d fail", m_val);
		}
		break;
	default:
		FTS_ERROR("mode(%d) unsupport", mode);
		ret = -EINVAL;
		break;
	}

	return ret;
}

static struct notifier_block fts_psy_nb;
static struct work_struct fts_charger_work;

/* Publish and drain work against the same lock as the close barrier. */
void fts_charger_refresh(void)
{
	unsigned long flags;

	spin_lock_irqsave(&fts_data->irq_lock, flags);
	if (smp_load_acquire(&fts_data->io_active))
		schedule_work(&fts_charger_work);
	spin_unlock_irqrestore(&fts_data->irq_lock, flags);
}

void fts_charger_quiesce(void)
{
	cancel_work_sync(&fts_charger_work);
}

static void fts_charger_work_fn(struct work_struct *work)
{
	struct fts_ts_data *ts = fts_data;
	int online = power_supply_is_system_supplied();

	mutex_lock(&ts->recovery_lock);
	if (smp_load_acquire(&ts->io_active) && ts->fw_is_running && online >= 0 &&
	    !!online != ts->charger_mode && !fts_ex_mode_switch(MODE_CHARGER, !!online)) {
		ts->charger_mode = !!online;
		FTS_INFO("charger mode %s", online ? "on" : "off");
	}
	mutex_unlock(&ts->recovery_lock);
}

static int fts_psy_notifier_call(struct notifier_block *nb,
				 unsigned long event, void *data)
{
	if (event == PSY_EVENT_PROP_CHANGED)
		fts_charger_refresh();
	return NOTIFY_DONE;
}

int fts_ex_mode_recovery(struct fts_ts_data *ts_data)
{
	if (ts_data->glove_mode) {
		fts_ex_mode_switch(MODE_GLOVE, ENABLE);
	}

	if (ts_data->cover_mode) {
		fts_ex_mode_switch(MODE_COVER, ENABLE);
	}

	if (ts_data->charger_mode) {
		fts_ex_mode_switch(MODE_CHARGER, ENABLE);
	}

	if (ts_data->edge_mode) {
		fts_ex_mode_switch(MODE_EDGE, ts_data->edge_mode);
	}

	return 0;
}

int fts_ex_mode_init(struct fts_ts_data *ts_data)
{
	int ret = 0;

	ts_data->glove_mode = DISABLE;
	ts_data->cover_mode = DISABLE;
	ts_data->charger_mode = DISABLE;
	ts_data->edge_mode = DISABLE;

	INIT_WORK(&fts_charger_work, fts_charger_work_fn);
	fts_psy_nb.notifier_call = fts_psy_notifier_call;
	ret = power_supply_reg_notifier(&fts_psy_nb);
	if (ret < 0)
		FTS_ERROR("register power_supply notifier fail: %d", ret);
	return ret;
}

int fts_ex_mode_exit(struct fts_ts_data *ts_data)
{
	power_supply_unreg_notifier(&fts_psy_nb);
	cancel_work_sync(&fts_charger_work);
	return 0;
}
