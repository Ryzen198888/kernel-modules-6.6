/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _LINUX_LANCELOT_J19_TOUCH_H
#define _LINUX_LANCELOT_J19_TOUCH_H

#include <linux/types.h>

struct drm_panel;

/* Caller holds panel->follower_lock; false for LK-only handoff. */
bool lancelot_j19_touch_ready(struct drm_panel *panel);

#endif
