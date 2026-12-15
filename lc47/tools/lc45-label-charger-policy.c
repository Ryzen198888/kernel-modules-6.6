/* LC45 offline genfs label correction, no access-vector changes.
 * Link with the newer existing nothingos5-lancelot selinux-host/libsepol.
 * See scratch/lc45-charging-20261214/policy-correction.json for its pinned hash.
 * Input/output must be different files; never operates on a live policy. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sepol/policydb/policydb.h>
#include <sepol/policydb/context.h>

int main(int argc, char **argv)
{
 const char *path = "/devices/platform/11004000.i2c/i2c-7/7-0055/power_supply/smb1351-usb";
 const char *reference = "/devices/platform/11004000.i2c7/i2c-7/7-0055/power_supply/parallel";
 if (argc != 3 || !strcmp(argv[1], argv[2])) return 2;
 FILE *in = fopen(argv[1], "rb");
 if (!in) return 3;
 struct policy_file pf;
 policy_file_init(&pf); pf.type = PF_USE_STDIO; pf.fp = in;
 policydb_t p;
 if (policydb_init(&p) || policydb_read(&p, &pf, 0)) return 4;
 fclose(in);
 genfs_t *g;
 for (g = p.genfs; g && strcmp(g->fstype, "sysfs"); g = g->next) {}
 if (!g) return 5;
 ocontext_t *ref = NULL;
 for (ocontext_t *c = g->head; c; c = c->next) {
  if (!strcmp(c->u.name, path)) return 6;
  if (!strcmp(c->u.name, reference)) ref = c;
 }
 if (!ref || strcmp(p.p_type_val_to_name[ref->context[0].type - 1], "sysfs_batteryinfo")) return 7;
 ocontext_t *added = calloc(1, sizeof(*added));
 if (!added || !(added->u.name = strdup(path)) || context_cpy(&added->context[0], &ref->context[0])) return 8;
 /* Kernel and libsepol use first matching prefix; longest paths precede parents. */
 ocontext_t **pos = &g->head;
 while (*pos && strlen((*pos)->u.name) >= strlen(path)) pos = &(*pos)->next;
 added->next = *pos; *pos = added;
 FILE *out = fopen(argv[2], "wbx");
 if (!out) return 9;
 policy_file_init(&pf); pf.type = PF_USE_STDIO; pf.fp = out;
 int ret = policydb_write(&p, &pf);
 if (fclose(out)) ret = -1;
 policydb_destroy(&p);
 return ret ? 10 : 0;
}
