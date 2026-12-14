// SPDX-License-Identifier: GPL-2.0-only
/* Bounded scheduling evidence. No watchdog, device register or storage writes. */
#include <linux/cpu.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/random.h>
#include <linux/workqueue.h>

#define LC_CPUS 8
#define LC_SAMPLES 61
#define LC_PERIOD (5 * HZ)

static char *run_id;
module_param(run_id, charp, 0444);
MODULE_PARM_DESC(run_id, "Required packaging nonce, 1..48 alphanumeric/hyphen bytes");
static char token[33];
module_param_string(token, token, sizeof(token), 0444);
MODULE_PARM_DESC(token, "Random per-load token (input ignored)");

struct lc_cpu {
	struct delayed_work work;
	unsigned int requested, count;
};
static struct lc_cpu slots[LC_CPUS];
static unsigned int used;
static struct workqueue_struct *queue;

static void lc_tick(struct work_struct *work)
{
	struct lc_cpu *slot = container_of(to_delayed_work(work), struct lc_cpu, work);
	/* requested != actual is evidence of migration, not per-CPU progress. */
	pr_notice("LC_EVIDENCE run=%s token=%s req=%u cpu=%u seq=%u ns=%llu\n",
		  run_id, token, slot->requested, raw_smp_processor_id(),
		  slot->count, (unsigned long long)ktime_get_boottime_ns());
	if (++slot->count < LC_SAMPLES)
		queue_delayed_work_on(slot->requested, queue, &slot->work, LC_PERIOD);
}

static int __init lc_start(void)
{
	u8 random[16];
	unsigned int i, cpu;
	if (!run_id || !*run_id || strlen(run_id) > 48)
		return -EINVAL;
	for (i = 0; run_id[i]; ++i)
		if (!((run_id[i] >= 'a' && run_id[i] <= 'z') ||
		      (run_id[i] >= 'A' && run_id[i] <= 'Z') ||
		      (run_id[i] >= '0' && run_id[i] <= '9') || run_id[i] == '-'))
			return -EINVAL;
	get_random_bytes(random, sizeof(random));
	snprintf(token, sizeof(token), "%*phN", (int)sizeof(random), random);
	cpus_read_lock();
	if (num_online_cpus() > LC_CPUS) {
		cpus_read_unlock();
		return -E2BIG;
	}
	queue = alloc_workqueue("lc_evidence", 0, 1);
	if (!queue) {
		cpus_read_unlock();
		return -ENOMEM;
	}
	for_each_online_cpu(cpu) {
		struct lc_cpu *slot = &slots[used++];
		slot->requested = cpu;
		INIT_DELAYED_WORK(&slot->work, lc_tick);
		queue_delayed_work_on(cpu, queue, &slot->work, 0);
	}
	cpus_read_unlock();
	return 0;
}

static void __exit lc_stop(void)
{
	unsigned int i;
	for (i = 0; i < used; ++i)
		cancel_delayed_work_sync(&slots[i].work);
	destroy_workqueue(queue);
}
module_init(lc_start);
module_exit(lc_stop);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Lancelot bounded independent kernel scheduling evidence");
