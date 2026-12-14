// SPDX-License-Identifier: GPL-2.0
/*
 * Legacy MediaTek boot-medium ABI used by the retained Beanpod VFS daemon.
 * Export the real LK atag,boot value; never substitute a board constant.
 */
#include <linux/device.h>
#include <linux/err.h>
#include <linux/module.h>
#include <linux/of.h>
#include <asm/unaligned.h>

static struct class *boot_class;
static struct device *boot_device;
static u32 boot_medium;

static ssize_t boot_type_show(struct device *dev,
		struct device_attribute *attr, char *buf)
{
	return sysfs_emit(buf, "%u\n", boot_medium);
}
static DEVICE_ATTR_RO(boot_type);

static struct attribute *boot_attrs[] = {
	&dev_attr_boot_type.attr,
	NULL,
};
static const struct attribute_group boot_group = {
	.name = "boot",
	.attrs = boot_attrs,
};

static int __init lancelot_bootinfo_init(void)
{
	struct device_node *chosen;
	const u8 *tag;
	int len, ret;

	chosen = of_find_node_by_path("/chosen");
	if (!chosen)
		chosen = of_find_node_by_path("/chosen@0");
	if (!chosen)
		return -ENODEV;

	/* LK stores four native little-endian u32s: size, tag, mode, medium. */
	tag = of_get_property(chosen, "atag,boot", &len);
	if (!tag || len < 4 * sizeof(u32)) {
		of_node_put(chosen);
		return -EINVAL;
	}
	boot_medium = get_unaligned_le32(tag + 3 * sizeof(u32));
	of_node_put(chosen);
	/* These are the existing MediaTek SDMMC=1 / UFS=2 ABI values. */
	if (boot_medium != 1 && boot_medium != 2)
		return -EINVAL;

	boot_class = class_create("BOOT");
	if (IS_ERR(boot_class))
		return PTR_ERR(boot_class);
	boot_device = device_create(boot_class, NULL, 0, NULL, "BOOT");
	if (IS_ERR(boot_device)) {
		ret = PTR_ERR(boot_device);
		goto destroy_class;
	}
	ret = sysfs_create_group(&boot_device->kobj, &boot_group);
	if (ret)
		goto unregister_device;
	pr_info("lancelot_bootinfo: LK boot medium %u, legacy read-only ABI ready\n",
		boot_medium);
	return 0;

unregister_device:
	device_unregister(boot_device);
destroy_class:
	class_destroy(boot_class);
	return ret;
}

static void __exit lancelot_bootinfo_exit(void)
{
	sysfs_remove_group(&boot_device->kobj, &boot_group);
	device_unregister(boot_device);
	class_destroy(boot_class);
}
module_init(lancelot_bootinfo_init);
module_exit(lancelot_bootinfo_exit);
MODULE_DESCRIPTION("LK-derived read-only legacy MediaTek boot-medium ABI");
MODULE_LICENSE("GPL");
