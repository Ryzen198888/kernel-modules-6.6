/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _LINUX_XIAOMI_LCM_H
#define _LINUX_XIAOMI_LCM_H

#include <linux/errno.h>
#include <linux/of.h>
#include <linux/string.h>

/* MTK's videolfb tag: u64 base, u32 found/fps/vram, then LCM name. */
static inline int xiaomi_lcm_name(char *name, size_t capacity)
{
	struct device_node *chosen;
	const char *value = NULL, *tag;
	size_t length = 0;
	int size, ret = -ENODEV;

	chosen = of_find_node_by_path("/chosen");
	if (!chosen)
		chosen = of_find_node_by_path("/chosen@0");
	if (!chosen)
		return ret;

	tag = of_get_property(chosen, "atag,videolfb", &size);
	if (tag && size > 20) {
		value = tag + 20;
		length = strnlen(value, size - 20);
		if (length == (size_t)(size - 20))
			value = NULL;
	}
	if (!value || !length) {
		if (!of_property_read_string(chosen, "atag,videolfb-lcmname", &value))
			length = strlen(value);
		else
			value = NULL;
	}
	if (!value || !length) {
		const char *bootargs, *p;

		value = NULL;
		if (!of_property_read_string(chosen, "bootargs", &bootargs)) {
			p = bootargs;
			while ((p = strstr(p, "LCM_name="))) {
				if (p == bootargs || p[-1] == ' ') {
					value = p + strlen("LCM_name=");
					length = strcspn(value, " \t\n");
					break;
				}
				p++;
			}
		}
	}
	if (value && length && length < capacity) {
		memcpy(name, value, length);
		name[length] = '\0';
		ret = 0;
	}
	of_node_put(chosen);
	return ret;
}
#endif
