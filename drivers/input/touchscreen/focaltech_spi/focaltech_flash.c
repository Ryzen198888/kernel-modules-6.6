/*
 *
 * FocalTech fts TouchScreen driver.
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
* File Name: focaltech_flash.c
*
* Author: Focaltech Driver Team
*
* Created: 2017-12-06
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
#include "focaltech_flash.h"
#include <linux/firmware.h>

#define HUAXING_FW "focaltech_ts_fw_huaxing.bin"
MODULE_FIRMWARE(HUAXING_FW);
static const struct firmware *huaxing;
#define FTS_READ_BOOT_ID_TIMEOUT					3
#define FTS_FLASH_PACKET_LENGTH_SPI_LOW			 (4 * 1024 - 4)
#define FTS_FLASH_PACKET_LENGTH_SPI				 (32 * 1024 - 16)
/* Huaqin add for HQ-173111 by gaoxue at 2021/12/18 start */
#define FTS_TP_INFO "tp_info"
/* Huaqin add for HQ-173111 by gaoxue at 2021/12/18 end */
static struct proc_dir_entry *FTS_proc_tp_info_entry;


/*****************************************************************************
* Private enumerations, structures and unions using typedef
*****************************************************************************/

/*****************************************************************************
* Global variable or extern global variabls/functions
*****************************************************************************/
struct upgrade_setting_nf upgrade_setting_list[] = {
	{0x87, 0x19, 0, (64 * 1024), (128 * 1024), 0x00, 0x02, 8,  1, 0, 1, 0},
	{0x86, 0x22, 0, (64 * 1024), (128 * 1024), 0x00, 0x02, 8,  1, 0, 0, 0},
	{0x87, 0x56, 0, (88 * 1024), 32766,		0xA5, 0x01, 8,  0, 1, 0, 1},
	{0x80, 0x09, 0, (88 * 1024), 32766,		0xA5, 0x01, 8,  0, 1, 0, 1},
	{0x86, 0x32, 0, (64 * 1024), (128 * 1024), 0xA5, 0x01, 12, 0, 0, 0, 0},
	{0x86, 0x42, 0, (64 * 1024), (128 * 1024), 0xA5, 0x01, 12, 0, 0, 0, 0},
	{0x87, 0x20, 0, (88 * 1024), (128 * 1024), 0xA5, 0x01, 8,  0, 1, 0, 1},
	{0x87, 0x22, 0, (88 * 1024), (128 * 1024), 0xA5, 0x01, 8,  0, 1, 0, 1},
	{0x82, 0x01, 0, (96 * 1024), (128 * 1024), 0xA5, 0x01, 8,  0, 1, 0, 0},
};

struct fts_upgrade *fwupgrade;
static u8 fw_version;


static int fts_check_bootid(void)
{
	int ret = 0;
	u8 cmd = 0;
	u8 id[2] = { 0 };
	struct fts_upgrade *upg = fwupgrade;
	struct ft_chip_t *chip_id;

	if (!upg || !upg->ts_data || !upg->setting_nf) {
		FTS_ERROR("upgrade/ts_data/setting_nf is null");
		return -EINVAL;
	}

	chip_id = &upg->ts_data->ic_info.ids;

	cmd = FTS_CMD_READ_ID;
	ret = fts_read(&cmd, 1, id, 2);
	if (ret < 0) {
		FTS_ERROR("read boot id(0x%02x 0x%02x) fail", id[0], id[1]);
		return ret;
	}

	FTS_INFO("read boot id:0x%02x 0x%02x", id[0], id[1]);
	if ((chip_id->rom_idh == id[0]) && (chip_id->rom_idl == id[1])) {
		return 0;
	}

	return -EIO;
}

static int fts_fwupg_hardware_reset_to_boot(void)
{
	return fts_reset_proc(0);
}

static int fts_enter_into_boot(void)
{
	int ret = 0;
	int i = 0;
	int j = 0;
	u8 cmd[2] = { 0 };
	struct fts_upgrade *upg = fwupgrade;

	if (!upg || !upg->ts_data || !upg->setting_nf) {
		FTS_ERROR("upgrade/ts_data/setting_nf is null");
		return -EINVAL;
	}

	FTS_INFO("enter into boot environment");
	for (i = 0; i < 3; i++) {
		/* hardware tp reset to boot */
		ret = fts_fwupg_hardware_reset_to_boot();
		if (ret)
			return ret;
		mdelay(upg->setting_nf->delay_init);

		/* enter into boot & check boot id*/
		for (j = 0; j < FTS_READ_BOOT_ID_TIMEOUT; j++) {
			cmd[0] = FTS_CMD_START1;
			ret = fts_write(cmd, 1);
			if (ret >= 0) {
				mdelay(upg->setting_nf->delay_init);
				ret = fts_check_bootid();
				if (0 == ret) {
					FTS_INFO("boot id check pass, retry=%d", i);
					return 0;
				}
			}
		}
	}

	return -EIO;
}

static bool fts_check_fast_download(void)
{
	int ret = 0;
	u8 cmd[6] = {0xF2, 0x00, 0x78, 0x0A, 0x00, 0x02};
	u8 value = 0;
	u8 value2[2] = { 0 };

	ret = fts_read_reg(0xdb, &value);
	if (ret < 0) {
		FTS_ERROR("read 0xdb fail");
		goto read_err;
	}

	ret = fts_read(cmd, 6, value2, 2);
	if (ret < 0) {
		FTS_ERROR("read f2 fail");
		goto read_err;
	}

	FTS_INFO("0xdb = 0x%x, 0xF2 = 0x%x", value, value2[0]);
	if ((value >= 0x18) && (value2[0] == 0x55)) {
		FTS_INFO("IC support fast-download");
		return true;
	}

read_err:
	FTS_INFO("IC not support fast-download");
	return false;
}

static int fts_dpram_write_pe(u32 saddr, const u8 *buf, u32 len, bool wpram)
{
	int ret = 0;
	int i = 0;
	int j = 0;
	u8 *cmd = NULL;
	u32 addr = 0;
	u32 offset = 0;
	u32 remainder = 0;
	u32 packet_number = 0;
	u32 packet_len = 0;
	u32 packet_size = FTS_FLASH_PACKET_LENGTH_SPI;
	bool fd_support = true;
	struct fts_upgrade *upg = fwupgrade;

	FTS_INFO("dpram write");
	if (!upg || !upg->ts_data || !upg->setting_nf) {
		FTS_ERROR("upgrade/ts_data/setting_nf is null");
		return -EINVAL;
	}

	if (!buf) {
		FTS_ERROR("fw buf is null");
		return -EINVAL;
	}

	if ((len < FTS_MIN_LEN) || (len > upg->setting_nf->app2_offset)) {
		FTS_ERROR("fw length(%d) fail", len);
		return -EINVAL;
	}

	if (upg->setting_nf->fd_check) {
		fd_support = fts_check_fast_download();
		if (!fd_support)
			packet_size = FTS_FLASH_PACKET_LENGTH_SPI_LOW;
	}

	cmd = vmalloc(packet_size + FTS_CMD_WRITE_LEN + 1);
	if (NULL == cmd) {
		FTS_ERROR("malloc memory for pram write buffer fail");
		return -ENOMEM;
	}
	memset(cmd, 0, packet_size + FTS_CMD_WRITE_LEN + 1);

	packet_number = len / packet_size;
	remainder = len % packet_size;
	if (remainder > 0)
		packet_number++;
	packet_len = packet_size;
	FTS_INFO("write data, num:%d remainder:%d", packet_number, remainder);

	cmd[0] = FTS_ROMBOOT_CMD_WRITE;
	for (i = 0; i < packet_number; i++) {
		offset = i * packet_size;
		addr = saddr + offset;
		cmd[1] = BYTE_OFF_16(addr);
		cmd[2] = BYTE_OFF_8(addr);
		cmd[3] = BYTE_OFF_0(addr);

		/* last packet */
		if ((i == (packet_number - 1)) && remainder)
			packet_len = remainder;
		cmd[4] = BYTE_OFF_8(packet_len);
		cmd[5] = BYTE_OFF_0(packet_len);

		for (j = 0; j < packet_len; j++) {
			cmd[FTS_CMD_WRITE_LEN + j] = buf[offset + j];
		}

		ret = fts_write(&cmd[0], FTS_CMD_WRITE_LEN + packet_len);
		if (ret < 0) {
			FTS_ERROR("write fw to pram(%d) fail", i);
			goto write_pram_err;
		}

		if (!fd_support)
			mdelay(3);
	}

write_pram_err:
	if (cmd) {
		vfree(cmd);
		cmd = NULL;
	}
	return ret;
}

static int fts_dpram_write(u32 saddr, const u8 *buf, u32 len, bool wpram)
{
	int ret = 0;
	int i = 0;
	int j = 0;
	u8 *cmd = NULL;
	u32 addr = 0;
	u32 baseaddr = wpram ? FTS_PRAM_SADDR : FTS_DRAM_SADDR;
	u32 offset = 0;
	u32 remainder = 0;
	u32 packet_number = 0;
	u32 packet_len = 0;
	u32 packet_size = FTS_FLASH_PACKET_LENGTH_SPI;
	struct fts_upgrade *upg = fwupgrade;

	FTS_INFO("dpram write");
	if (!upg || !upg->ts_data || !upg->setting_nf) {
		FTS_ERROR("upgrade/ts_data/setting_nf is null");
		return -EINVAL;
	}

	if (!buf) {
		FTS_ERROR("fw buf is null");
		return -EINVAL;
	}

	if ((len < FTS_MIN_LEN) || (len > upg->setting_nf->app2_offset)) {
		FTS_ERROR("fw length(%d) fail", len);
		return -EINVAL;
	}

	cmd = vmalloc(packet_size + FTS_CMD_WRITE_LEN + 1);
	if (NULL == cmd) {
		FTS_ERROR("malloc memory for pram write buffer fail");
		return -ENOMEM;
	}
	memset(cmd, 0, packet_size + FTS_CMD_WRITE_LEN + 1);

	packet_number = len / packet_size;
	remainder = len % packet_size;
	if (remainder > 0)
		packet_number++;
	packet_len = packet_size;
	FTS_INFO("write data, num:%d remainder:%d", packet_number, remainder);

	for (i = 0; i < packet_number; i++) {
		offset = i * packet_size;
		addr = saddr + offset + baseaddr;
		/* last packet */
		if ((i == (packet_number - 1)) && remainder)
			packet_len = remainder;

		/* set pram address */
		cmd[0] = FTS_ROMBOOT_CMD_SET_PRAM_ADDR;
		cmd[1] = BYTE_OFF_16(addr);
		cmd[2] = BYTE_OFF_8(addr);
		cmd[3] = BYTE_OFF_0(addr);
		ret = fts_write(&cmd[0], FTS_ROMBOOT_CMD_SET_PRAM_ADDR_LEN);
		if (ret < 0) {
			FTS_ERROR("set pram(%d) addr(%d) fail", i, addr);
			goto write_pram_err;
		}

		/* write pram data */
		cmd[0] = FTS_ROMBOOT_CMD_WRITE;
		for (j = 0; j < packet_len; j++) {
			cmd[1 + j] = buf[offset + j];
		}
		ret = fts_write(&cmd[0], 1 + packet_len);
		if (ret < 0) {
			FTS_ERROR("write fw to pram(%d) fail", i);
			goto write_pram_err;
		}
	}

write_pram_err:
	if (cmd) {
		vfree(cmd);
		cmd = NULL;
	}
	return ret;
}

static int fts_ecc_cal_tp(u32 ecc_saddr, u32 ecc_len, u16 *ecc_value)
{
	int ret = 0;
	int i = 0;
	u8 cmd[FTS_ROMBOOT_CMD_ECC_NEW_LEN] = { 0 };
	u8 value[2] = { 0 };
	struct fts_upgrade *upg = fwupgrade;

	FTS_INFO("ecc calc in tp");
	if (!upg || !upg->ts_data || !upg->setting_nf) {
		FTS_ERROR("upgrade/ts_data/setting_nf is null");
		return -EINVAL;
	}

	cmd[0] = FTS_ROMBOOT_CMD_ECC;
	cmd[1] = BYTE_OFF_16(ecc_saddr);
	cmd[2] = BYTE_OFF_8(ecc_saddr);
	cmd[3] = BYTE_OFF_0(ecc_saddr);
	cmd[4] = BYTE_OFF_16(ecc_len);
	cmd[5] = BYTE_OFF_8(ecc_len);
	cmd[6] = BYTE_OFF_0(ecc_len);

	/* make boot to calculate ecc in pram */
	ret = fts_write(cmd, FTS_ROMBOOT_CMD_ECC_NEW_LEN);
	if (ret < 0) {
		FTS_ERROR("ecc calc cmd fail");
		return ret;
	}
	mdelay(2);

	/* wait boot calculate ecc finish */
	cmd[0] = FTS_ROMBOOT_CMD_ECC_FINISH;
	for (i = 0; i < FTS_ECC_FINISH_TIMEOUT; i++) {
		ret = fts_read(cmd, 1, value, 1);
		if (ret < 0) {
			FTS_ERROR("ecc finish cmd fail");
			return ret;
		}
		if (upg->setting_nf->eccok_val == value[0])
			break;
		mdelay(1);
	}
	if (i >= FTS_ECC_FINISH_TIMEOUT) {
		FTS_ERROR("wait ecc finish timeout,ecc_finish=%x", value[0]);
		return -EIO;
	}

	/* get ecc value calculate in boot */
	cmd[0] = FTS_ROMBOOT_CMD_ECC_READ;
	ret = fts_read(cmd, 1, value, 2);
	if (ret < 0) {
		FTS_ERROR("ecc read cmd fail");
		return ret;
	}

	*ecc_value = ((u16)(value[0] << 8) + value[1]) & 0x0000FFFF;
	return 0;
}

static int fts_ecc_cal_host(const u8 *data, u32 data_len, u16 *ecc_value)
{
	u16 ecc = 0;
	u32 i = 0;
	u32 j = 0;
	u16 al2_fcs_coef = AL2_FCS_COEF;

	for (i = 0; i < data_len; i += 2) {
		ecc ^= ((data[i] << 8) | (data[i + 1]));
		for (j = 0; j < 16; j++) {
			if (ecc & 0x01)
				ecc = (u16)((ecc >> 1) ^ al2_fcs_coef);
			else
				ecc >>= 1;
		}
	}

	*ecc_value = ecc & 0x0000FFFF;
	return 0;
}

static int fts_ecc_check(const u8 *buf, u32 len, u32 ecc_saddr)
{
	int ret = 0;
	int i = 0;
	u16 ecc_in_host = 0;
	u16 ecc_in_tp = 0;
	int packet_length = 0;
	int packet_number = 0;
	int packet_remainder = 0;
	int offset = 0;
	u32 packet_size = FTS_MAX_LEN_FILE;
	struct fts_upgrade *upg = fwupgrade;

	FTS_INFO("ecc check");
	if (!upg || !upg->ts_data || !upg->setting_nf) {
		FTS_ERROR("upgrade/ts_data/setting_nf is null");
		return -EINVAL;
	}

	if (upg->setting_nf->ecclen_max) {
		packet_size = upg->setting_nf->ecclen_max;
	}

	packet_number = len / packet_size;
	packet_remainder = len % packet_size;
	if (packet_remainder)
		packet_number++;
	packet_length = packet_size;

	for (i = 0; i < packet_number; i++) {
		/* last packet */
		if ((i == (packet_number - 1)) && packet_remainder)
			packet_length = packet_remainder;

		ret = fts_ecc_cal_host(buf + offset, packet_length, &ecc_in_host);
		if (ret < 0) {
			FTS_ERROR("ecc in host calc fail");
			return ret;
		}

		ret = fts_ecc_cal_tp(ecc_saddr + offset, packet_length, &ecc_in_tp);
		if (ret < 0) {
			FTS_ERROR("ecc in tp calc fail");
			return ret;
		}

		FTS_INFO("ecc in tp:%04x,host:%04x,i:%d", ecc_in_tp, ecc_in_host, i);
		if (ecc_in_tp != ecc_in_host) {
			FTS_ERROR("ecc_in_tp(%x) != ecc_in_host(%x), ecc check fail",
					  ecc_in_tp, ecc_in_host);
			return -EIO;
		}

		offset += packet_length;
	}

	return 0;
}

static int fts_pram_write_ecc(const u8 *buf, u32 len)
{
	int ret = 0;
	u32 pram_app_size = 0;
	u16 code_len = 0;
	u16 code_len_n = 0;
	u32 pram_start_addr = 0;
	struct fts_upgrade *upg = fwupgrade;

	FTS_INFO("begin to write pram app(bin len:%d)", len);
	if (!upg || !upg->setting_nf) {
		FTS_ERROR("upgrade/setting_nf is null");
		return -EINVAL;
	}

	/* get pram app length */
	code_len = ((u16)buf[FTS_APP_INFO_OFFSET + 0] << 8)
			   + buf[FTS_APP_INFO_OFFSET + 1];
	code_len_n = ((u16)buf[FTS_APP_INFO_OFFSET + 2] << 8)
				 + buf[FTS_APP_INFO_OFFSET + 3];
	if ((code_len + code_len_n) != 0xFFFF) {
		FTS_ERROR("pram code len(%x %x) fail", code_len, code_len_n);
		return -EINVAL;
	}

	if (upg->setting_nf->half_length)
		pram_app_size = ((u32)code_len) * 2;
	else
		pram_app_size = (u32)code_len;
	FTS_INFO("pram app length in fact:%d", pram_app_size);

	if (!pram_app_size || pram_app_size > len || (pram_app_size & 1))
		return -EINVAL;

	/* write pram */
	if (upg->setting_nf->spi_pe)
		ret = fts_dpram_write_pe(pram_start_addr, buf, pram_app_size, true);
	else
		ret = fts_dpram_write(pram_start_addr, buf, pram_app_size, true);
	if (ret < 0) {
		FTS_ERROR("write pram fail");
		return ret;
	}

	/* check ecc */
	ret = fts_ecc_check(buf, pram_app_size, pram_start_addr);
	if (ret < 0) {
		FTS_ERROR("pram ecc check fail");
		return ret;
	}

	FTS_INFO("pram app write successfully");
	return 0;
}

static int fts_dram_write_ecc(const u8 *buf, u32 len)
{
	int ret = 0;
	u32 dram_size = 0;
	u32 pram_app_size = 0;
	u32 dram_start_addr = 0;
	u16 const_len = 0;
	u16 const_len_n = 0;
	const u8 *dram_buf = NULL;
	struct fts_upgrade *upg = fwupgrade;

	FTS_INFO("begin to write dram data(bin len:%d)", len);
	if (!upg || !upg->setting_nf) {
		FTS_ERROR("upgrade/setting_nf is null");
		return -EINVAL;
	}

	/* get dram data length */
	const_len = ((u16)buf[FTS_APP_INFO_OFFSET + 0x8] << 8)
				+ buf[FTS_APP_INFO_OFFSET + 0x9];
	const_len_n = ((u16)buf[FTS_APP_INFO_OFFSET + 0x0A] << 8)
				  + buf[FTS_APP_INFO_OFFSET + 0x0B];
	if (((const_len + const_len_n) != 0xFFFF) || (const_len == 0)) {
		FTS_INFO("no support dram,const len(%x %x)", const_len, const_len_n);
		return 0;
	}

	if (upg->setting_nf->half_length)
		dram_size = ((u32)const_len) * 2;
	else
		dram_size = (u32)const_len;

	pram_app_size = ((u32)(((u16)buf[FTS_APP_INFO_OFFSET + 0] << 8)
						   + buf[FTS_APP_INFO_OFFSET + 1])) * 2;

	dram_buf = buf + pram_app_size;
	FTS_INFO("dram buf length in fact:%d,offset:%d", dram_size, pram_app_size);
	/* write pram */
	ret = fts_dpram_write(dram_start_addr, dram_buf, dram_size, false);
	if (ret < 0) {
		FTS_ERROR("write dram fail");
		return ret;
	}

	/* check ecc */
	ret = fts_ecc_check(dram_buf, dram_size, dram_start_addr);
	if (ret < 0) {
		FTS_ERROR("dram ecc check fail");
		return ret;
	}

	FTS_INFO("dram data write successfully");
	return 0;
}

static int fts_pram_start(void)
{
	int ret = 0;
	u8 cmd = FTS_ROMBOOT_CMD_START_APP;

	FTS_INFO("remap to start pram");
	ret = fts_write(&cmd, 1);
	if (ret < 0) {
		FTS_ERROR("write start pram cmd fail");
		return ret;
	}

	msleep(10);
	return 0;
}

/*
 * description: download fw to IC and run
 *
 * param - buf: const, fw data buffer
 *		 len: length of fw
 *
 * return 0 if success, otherwise return error code
 */
static int fts_fw_write_start(const u8 *buf, u32 len, bool need_reset)
{
	int ret = 0;
	struct fts_upgrade *upg = fwupgrade;

	FTS_INFO("begin to write and start fw(bin len:%d)", len);
	if (!upg || !upg->ts_data || !upg->setting_nf) {
		FTS_ERROR("upgrade/ts_data/setting_nf is null");
		return -EINVAL;
	}

	upg->ts_data->fw_is_running = false;

	if (need_reset) {
		/* enter into boot environment */
		ret = fts_enter_into_boot();
		if (ret < 0) {
			FTS_ERROR("enter into boot environment fail");
			return ret;
		}
	}

	/* write pram */
	ret = fts_pram_write_ecc(buf, len);
	if (ret < 0) {
		FTS_ERROR("write pram fail");
		return ret;
	}

	if (upg->setting_nf->drwr_support) {
		/* write dram */
		ret = fts_dram_write_ecc(buf, len);
		if (ret < 0) {
			FTS_ERROR("write dram fail");
			return ret;
		}
	}

	/* remap pram and run fw */
	ret = fts_pram_start();
	if (ret < 0) {
		FTS_ERROR("pram start fail");
		return ret;
	}

	/* Switch to application framing only after the PRAM start command. */
	upg->ts_data->fw_is_running = true;
	ret = fts_wait_tp_to_valid();
	if (!ret) {
		int attempt;

		for (attempt = 0; attempt < 3; attempt++) {
			ret = fts_read_reg(FTS_REG_FW_VER, &fw_version);
			if (ret == -EHOSTDOWN || (!ret && fw_version == 0x0f))
				break;
			msleep(20);
		}
	}
	if (!ret && fw_version != 0x0f)
		ret = -ENODEV;
	if (ret) {
		upg->ts_data->fw_is_running = false;
		FTS_ERROR("Huaxing firmware verification failed %d, version=0x%02x", ret, fw_version);
		return ret;
	}
	FTS_INFO("LC42 firmware initialized: chip=0x8719 version=0x%02x", fw_version);
	return 0;
}

/* Serialized by the panel callbacks while closed, or recovery_lock when active. */
int fts_enter_normal_fw(void)
{
	if (!huaxing)
		return -ENODATA;
	return fts_fw_write_start(huaxing->data, huaxing->size, true);
}

int fts_fw_recovery(void)
{
	u8 state;
	int ret;

	fts_data->fw_is_running = false;
	ret = fts_check_bootid();
	if (!ret)
		ret = fts_read_reg(0xD0, &state);
	if (ret || state != fwupgrade->setting_nf->upgsts_boot)
		return ret ?: -EIO;
	ret = fts_fw_write_start(huaxing->data, huaxing->size, false);
	if (!ret)
		fts_ex_mode_recovery(fts_data);
	return ret;
}

static int fts_fwupg_init(struct fts_ts_data *ts_data)
{
	int i = 0;
	struct upgrade_setting_nf *setting = &upgrade_setting_list[0];
	int setting_count =
		sizeof(upgrade_setting_list) / sizeof(upgrade_setting_list[0]);

	FTS_INFO("fw upgrade init function");
	if (!ts_data || !ts_data->ts_workqueue) {
		FTS_ERROR("ts_data/workqueue is NULL, can't run upgrade function");
		return -EINVAL;
	}

	if (0 == setting_count) {
		FTS_ERROR("no upgrade settings in tp driver, init fail");
		return -ENODATA;
	}

	fwupgrade = (struct fts_upgrade *)kzalloc(sizeof(*fwupgrade), GFP_KERNEL);
	if (NULL == fwupgrade) {
		FTS_ERROR("malloc memory for upgrade fail");
		return -ENOMEM;
	}

	if (1 == setting_count) {
		fwupgrade->setting_nf = setting;
	} else {
		for (i = 0; i < setting_count; i++) {
			setting = &upgrade_setting_list[i];
			if ((setting->rom_idh == ts_data->ic_info.ids.rom_idh)
				&& (setting->rom_idl == ts_data->ic_info.ids.rom_idl)) {
				FTS_INFO("match upgrade setting,type(ID):0x%02x%02x",
						 setting->rom_idh, setting->rom_idl);
				fwupgrade->setting_nf = setting;
			}
		}
	}

	if (NULL == fwupgrade->setting_nf) {
		FTS_ERROR("no upgrade settings match, can't upgrade");
		kfree(fwupgrade);
		fwupgrade = NULL;
		return -ENODATA;
	}

	fwupgrade->ts_data = ts_data;
	ts_data->fw_ready = true;
	return 0;
}

int fts_fwupg_init_sync(struct fts_ts_data *ts_data)
{
	u16 ecc;
	int ret = fts_fwupg_init(ts_data);

	if (ret)
		return ret;
	ret = request_firmware_direct(&huaxing, HUAXING_FW, ts_data->dev);
	if (ret)
		return dev_err_probe(ts_data->dev, ret, "Huaxing RAM firmware\n");
	/* Check the signed Huaxing payload against the working 4.19 PRAM. */
	if (huaxing->size != 128 * 1024 || huaxing->data[FTS_APP_INFO_OFFSET] != 0xff ||
	    huaxing->data[FTS_APP_INFO_OFFSET + 1] != 0x90)
		return -EINVAL;
	fts_ecc_cal_host(huaxing->data, 65424, &ecc);
	if (ecc != 0x68ec)
		return -EBADMSG;
	FTS_INFO("LC42 %s loaded, %zu bytes, PRAM ECC %04x", HUAXING_FW, huaxing->size, ecc);
	return fts_enter_normal_fw();
}

int fts_fwupg_exit(struct fts_ts_data *ts_data)
{
	release_firmware(huaxing);
	huaxing = NULL;
	kfree(fwupgrade);
	fwupgrade = NULL;
	ts_data->fw_is_running = false;
	return 0;
}

static int32_t fts_tp_info_show(struct seq_file *m, void *v)
{
	seq_printf(m, "[Vendor]Huaxing, [TP-IC]: FT8719P,[FW]0x%x\n", fw_version);
	return 0;
}

static int32_t fts_tp_info_open(struct inode *inode, struct file *file)
{
	return single_open(file, fts_tp_info_show, NULL);
}

static const struct proc_ops fts_tp_info_fops = {
	.proc_open = fts_tp_info_open,
	.proc_read = seq_read,
	.proc_lseek = seq_lseek,
	.proc_release = single_release,
};

int32_t fts_extra_proc_init(void)
{
	FTS_proc_tp_info_entry = proc_create(FTS_TP_INFO, 0444, NULL, &fts_tp_info_fops);
	if (FTS_proc_tp_info_entry == NULL) {
		FTS_ERROR("create proc/%s Failed!\n", FTS_TP_INFO);
		return -ENOMEM;
	} else {
		FTS_INFO("create proc/%s Succeeded!\n", FTS_TP_INFO);
	}
	return 0;
}

void fts_extra_proc_deinit(void)
{
	if (FTS_proc_tp_info_entry != NULL) {
		remove_proc_entry(FTS_TP_INFO, NULL);
		FTS_proc_tp_info_entry = NULL;
		FTS_INFO("Removed /proc/%s\n", FTS_TP_INFO);
	}
}


