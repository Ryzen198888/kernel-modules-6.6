/*
 *
 * FocalTech TouchScreen driver.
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
* File Name: Focaltech_ex_fun.c
*
* Author: Focaltech Driver Team
*
* Created: 2016-08-08
*
* Abstract:
*
* Reference:
*
*****************************************************************************/

/*****************************************************************************
* 1.Included header files
*****************************************************************************/
#include "focaltech_core.h"

/*****************************************************************************
* Private constant and macro definitions using #define
*****************************************************************************/
/* Only the read-only donor identification interface is used on Lancelot. */
#if FOCAL_LOCKDOWN
static struct proc_dir_entry *focal_proc_create_tp_lock_down;
#endif

#if FOCAL_LOCKDOWN
static int focal_tp_lock_down_info_show(struct seq_file *m, void *data)
{
	seq_printf(m, "%s\n", fts_data->fts_lockdowninfo);
	return 0;
}

static int focal_tp_lock_down_info_open(struct inode *inode, struct file *file)
{
	return single_open(file, focal_tp_lock_down_info_show, inode->i_private);
}

static const struct proc_ops proc_tp_lock_down_info_fops = {
	.proc_open = focal_tp_lock_down_info_open,
	.proc_read = seq_read,
	.proc_release = single_release,
};

int focal_proc_tp_lockdown_info(void)
{
	focal_proc_create_tp_lock_down = proc_create("tp_lockdown_info", 0444, NULL, &proc_tp_lock_down_info_fops);
	if (!focal_proc_create_tp_lock_down) {
		FTS_ERROR("Failed to create focal_tp_lockdown_info\n");
		return -EINVAL;
	} else {
		FTS_INFO("Sucess to creat focal_tp_lockdown_info /proc");
		return 0;
	}
	return 0;
}

void focal_lockdown_proc_deinit(void)
{
	if (focal_proc_create_tp_lock_down != NULL) {
		remove_proc_entry("tp_lockdown_info", NULL);
		focal_proc_create_tp_lock_down = NULL;
		FTS_INFO("Removed /proc/%s\n", "tp_lockdown_info");
	}
}
#endif
