import importlib.util
import json
import os
import pathlib
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "fs" / "usr" / "data" / "opencreator" / "startup" / "opencreator_updater.py"
SPEC = importlib.util.spec_from_file_location("opencreator_updater", MODULE)
up = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(up)

REL = "fs/usr/data/config"
SAVE = b"#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# [extruder]\n#*# pid_kp = 21.0\n"
V1 = b"[a]\nx: 1\n\n[b]\ny: 1\n\n[c]\nz: 1\n"
V2 = b"[a]\nx: 1\n\n[b]\ny: 2\n\n[c]\nz: 1\n"          # the update changes y


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"] + list(args),
                   cwd=str(cwd), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@unittest.skipUnless(shutil.which("git"), "needs git")
class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.tmp))  # git merge-file must not see the enclosing checkout
        self.repo, self.config = self.tmp / "repo", self.tmp / "config"
        self.config.mkdir()
        (self.repo / REL).mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")

    def commit(self, message="c", **files):
        for name, data in files.items():
            (self.repo / REL / (name + ".cfg")).write_bytes(data)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", message)

    def head(self):
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(self.repo), check=True,
                              stdout=subprocess.PIPE).stdout.decode().strip()

    def updater(self, repo=None, **kw):
        return up.Updater(self.config, repo or self.repo, REL, log_path=self.tmp / "log", **kw)

    def run_merge(self, u=None, **kw):
        u = u or self.updater()
        try:
            return u.merge_configs((u.repo / REL) if u.repo == self.repo else self.repo / REL, **kw)
        finally:
            u.cleanup()

    def base(self, name="p"):
        return (self.config / ".opencreator-updater" / "base" / (name + ".cfg")).read_bytes()

    def live(self, name="p"):
        return self.config / (name + ".cfg")

    def test_new_file_and_unchanged(self):
        self.commit(p=V1)
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live().read_bytes(), V1)
        self.assertEqual(self.base(), V1)
        self.updater().record_success([])
        self.assertEqual(self.run_merge(), (False, []))

    def test_subfolder_configs(self):
        (self.repo / REL / "AFC").mkdir()
        self.commit(**{"AFC/AFC": V1})
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live("AFC/AFC").read_bytes(), V1)
        self.assertEqual(self.base("AFC/AFC"), V1)
        self.updater().record_success([])
        self.live("AFC/AFC").write_bytes(V1.replace(b"x: 1", b"x: 9"))   # user edit
        self.commit(**{"AFC/AFC": V2})
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live("AFC/AFC").read_bytes(), V2.replace(b"x: 1", b"x: 9"))

    def test_edit_and_update_merge(self):
        self.commit(p=V1)
        self.run_merge(); self.updater().record_success([])
        self.live().write_bytes(V1.replace(b"x: 1", b"x: 9") + SAVE)       # user edit + calibration
        self.commit(p=V2)
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live().read_bytes(), V2.replace(b"x: 1", b"x: 9") + SAVE)
        self.assertEqual(self.base(), V2)

    def test_conflict_leaves_live_untouched(self):
        self.commit(p=V1)
        self.run_merge(); self.updater().record_success([])
        edited = V1.replace(b"y: 1", b"y: 5")
        self.live().write_bytes(edited)
        self.commit(p=V2)
        changed, conflicts = self.run_merge()
        self.assertEqual(conflicts, ["p.cfg"])
        self.assertEqual(self.live().read_bytes(), edited)
        self.assertEqual(self.base(), V1)
        self.assertIn(b"<<<<<<< current", (self.config / "p.cfg.conflict").read_bytes())

    def test_force_commit_overwrites_only_files_changed_by_it(self):
        self.commit(p=V1, q=V1)
        self.run_merge(); self.updater().record_success([])
        self.live("p").write_bytes(V1.replace(b"x: 1", b"x: 9") + SAVE)
        self.live("q").write_bytes(V1.replace(b"x: 1", b"x: 9"))
        self.commit(p=V2)
        forced = self.head()
        self.commit(q=V2)
        u = self.updater()
        try:
            files = u.force_files([forced])
            self.assertEqual(files, {"p.cfg"})
            self.assertEqual(u.merge_configs(self.repo / REL, force_files=files), (True, []))
        finally:
            u.cleanup()
        self.assertEqual(self.live("p").read_bytes(), V2 + b"\n" + SAVE)
        self.assertEqual((self.config / "p.cfg.mine").read_bytes(),
                         V1.replace(b"x: 1", b"x: 9") + SAVE)
        self.assertEqual(self.live("q").read_bytes(), V2.replace(b"x: 1", b"x: 9"))
        self.assertFalse((self.config / "q.cfg.mine").exists())
        self.assertEqual((self.config / "q.cfg").read_bytes(), V2.replace(b"x: 1", b"x: 9"))
        self.assertEqual(self.base("p"), V2)
        self.assertEqual(self.base("q"), V2)

    def test_force_all_overwrites_even_unchanged_templates(self):
        self.commit(p=V1, q=V1)
        self.run_merge(); self.updater().record_success([])
        self.live("p").write_bytes(V1.replace(b"x: 1", b"x: 9") + SAVE)
        self.live("q").write_bytes(V1.replace(b"x: 1", b"x: 9"))
        u = self.updater()
        try:
            self.assertEqual(u.force_files(["all"]), {"*"})
            self.assertEqual(u.force_files(["defaults"]), {"*"})
            self.assertEqual(u.merge_configs(self.repo / REL, force_files={"*"}),
                             (True, []))
        finally:
            u.cleanup()
        self.assertEqual(self.live("p").read_bytes(), V1 + b"\n" + SAVE)
        self.assertEqual((self.config / "p.cfg.mine").read_bytes(),
                         V1.replace(b"x: 1", b"x: 9") + SAVE)
        self.assertEqual(self.live("q").read_bytes(), V1)
        self.assertEqual((self.config / "q.cfg.mine").read_bytes(),
                         V1.replace(b"x: 1", b"x: 9"))
        self.assertEqual(self.base("p"), V1)
        self.assertEqual(self.base("q"), V1)

    def test_force_files_validates_commits_history_and_applied(self):
        self.commit(p=V1)
        root = self.head()
        u = self.updater()
        try:
            with self.assertRaises(up.UpdateError):
                u.force_files(["not-a-hash"])
            with self.assertRaises(up.UpdateError):
                u.force_files(["deadbeef"])
            with self.assertRaises(up.UpdateError):
                u.force_files([root])                       # no parent in this checkout
            u.record_success([], root)
            self.assertEqual(u.force_files([root]), set())   # already applied
        finally:
            u.cleanup()
        self.assertIn("already applied", (self.tmp / "log").read_text())

    def test_urgent_conflict_takes_update_keeps_calibration_and_copy(self):
        self.commit(p=V1)
        self.run_merge(); self.updater().record_success([])
        edited = V1.replace(b"y: 1", b"y: 5") + SAVE
        self.live().write_bytes(edited)
        self.commit(p=V2)
        u = self.updater()
        try:
            changed, conflicts = u.merge_configs(self.repo / REL, urgent=True)
        finally:
            u.cleanup()
        self.assertEqual((changed, conflicts), (True, []))
        self.assertEqual(self.live().read_bytes(), V2 + b"\n" + SAVE)
        self.assertEqual((self.config / "p.cfg.mine").read_bytes(), edited)
        self.assertEqual(self.base(), V2)
        self.assertFalse((self.config / "p.cfg.conflict").exists())

    def test_urgent_drops_the_templates_own_save_config(self):
        tsave = SAVE.replace(b"21.0", b"99.0")   # the template's default calibration
        self.commit(p=V1 + tsave)
        self.run_merge(); self.updater().record_success([])
        self.live().write_bytes(V1.replace(b"y: 1", b"y: 5") + SAVE)
        self.commit(p=V2 + tsave)
        u = self.updater()
        try:
            self.assertEqual(u.merge_configs(self.repo / REL, urgent=True), (True, []))
        finally:
            u.cleanup()
        self.assertEqual(self.live().read_bytes(), V2 + b"\n" + SAVE)

    def test_repair_keeps_the_last_save_config(self):
        tsave = SAVE.replace(b"21.0", b"99.0")
        broken = V2 + tsave + b"\n" + SAVE
        self.live().write_bytes(broken)
        (self.config / ".opencreator-updater" / "base").mkdir(parents=True)
        (self.config / ".opencreator-updater" / "base" / "p.cfg").write_bytes(broken)  # bases left alone
        self.updater().repair_save_config()
        self.assertEqual(self.live().read_bytes(), V2 + SAVE)
        self.assertEqual((self.config / "p.cfg.before-save-fix").read_bytes(), broken)
        self.assertEqual(self.base(), broken)
        self.updater().repair_save_config()          # one block: nothing to do
        self.assertEqual(self.live().read_bytes(), V2 + SAVE)

    def heaters(self, mpc, saved):
        """A printer.cfg like ours: MPC in an include, PID only in SAVE_CONFIG."""
        plain = b"[include mpc.cfg]\n\n[extruder]\n#control: pid\npin: a\n\n[extruder1]\npin: b\n"
        block = up.SAVE_HEADER.encode()
        for name in ("extruder", "extruder1"):
            block += ("#*# [%s]\n" % name).encode() + saved + b"#*#\n"
        blocks = b"".join(b"%s[%s]\n%scontrol: mpc\n" % (p, n, p) for n in (b"extruder", b"extruder1")
                          for p in (b"" if mpc else b"#",))
        return {"printer": plain + b"\n" + block, "mpc": blocks}

    PID = b"#*# control = pid\n#*# pid_kp = 24.1\n#*# pid_ki = 4.2\n#*# pid_kd = 33.8\n"
    MPC = b"#*# pid_kp = 21.0\n#*# pid_ki = 3.0\n#*# pid_kd = 37.0\n#*# block_heat_capacity = 7.2\n"

    def test_mpc_turned_off_again_goes_back_to_pid(self):
        self.commit(**self.heaters(True, self.PID))
        self.run_merge(); self.updater().record_success([])
        calibrated = self.heaters(True, self.MPC)["printer"]     # saving took the control away
        self.live("printer").write_bytes(calibrated)
        u = self.updater()
        u.repair_heater_control()                                # MPC is on: nothing is wrong
        self.assertEqual(self.live("printer").read_bytes(), calibrated)
        self.commit(**self.heaters(False, self.PID))
        self.assertEqual(self.run_merge(u), (True, []))
        u.repair_heater_control()
        fixed = self.live("printer").read_bytes()
        # their own coefficients stay, and so does what MPC measured
        self.assertEqual(fixed, self.heaters(False, b"#*# control = pid\n" + self.MPC)["printer"])
        self.assertEqual((self.config / "printer.cfg.before-control-fix").read_bytes(), calibrated)
        u.repair_heater_control()
        self.assertEqual(self.live("printer").read_bytes(), fixed)

    def test_heater_control_is_left_alone_where_it_is_set(self):
        self.commit(**self.heaters(False, self.PID))
        own = b"[extruder]\ncontrol: watermark\n\n[include mine/*.cfg]\n"
        (self.config / "mine").mkdir()
        (self.config / "mine" / "a.cfg").write_bytes(b"[extruder1]\ncontrol = pid\n")
        for live in (own, self.heaters(False, self.PID)["printer"], b"[printer]\nx: 1\n"):
            self.live("printer").write_bytes(live)
            self.updater().repair_heater_control()
            self.assertEqual(self.live("printer").read_bytes(), live)

    def test_heater_control_without_a_save_config_block(self):
        self.commit(**self.heaters(False, self.PID))
        whole = self.heaters(False, self.PID)["printer"]
        self.live("printer").write_bytes(up.normalize(whole))
        self.live("mpc").write_bytes(self.heaters(False, self.PID)["mpc"])
        self.updater().repair_heater_control()
        fixed = self.live("printer").read_bytes()
        self.assertIn(b"\n" + up.SAVE_HEADER.encode(), fixed)
        self.assertEqual(up.Updater._saved_options(fixed), up.Updater._saved_options(whole))
        # one other line in the block and Klipper ignores all of it
        block = fixed[fixed.index(up.SAVE_HEADER.encode()):].decode().rstrip("\n").split("\n")
        self.assertTrue(all(l == "#*#" or l.startswith("#*# ") for l in block), block)

    def test_urgent_flag_counts_until_applied(self):
        self.commit(p=V1)
        u = self.updater()
        u.record_success([], self.head())
        self.commit("fix the macro --urgent", p=V2)
        self.commit("docs", p=V2 + b"\n")
        self.assertTrue(u.urgent())            # an unapplied commit says --urgent
        u.record_success([], self.head())
        self.commit("next", p=V1)
        self.assertFalse(u.urgent())
        self.commit("not--urgent", p=V2)       # only the whole word counts
        self.assertFalse(u.urgent())
        # a message that only mentions the flag doesn't count (4eee2c4's subject)
        self.commit("updater: --urgent takes the update over conflicts, restarts itself -nover", p=V1)
        self.assertFalse(u.urgent())
        self.commit("fix it --urgent -nover", p=V2)
        self.assertTrue(u.urgent())

    def test_crlf_live_merges(self):
        self.commit(p=V1)
        self.run_merge(); self.updater().record_success([])
        self.live().write_bytes(V1.replace(b"\n", b"\r\n"))
        self.commit(p=V2)
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live().read_bytes(), V2)

    def test_missing_base_recovered_from_history(self):
        self.commit(p=V1)
        self.live().write_bytes(V1 + SAVE)            # an unedited old copy, no base yet
        self.commit(p=V2)
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live().read_bytes(), V2 + SAVE)

    def test_missing_base_recovered_with_the_plugin_include(self):
        # oc_plugin.py adds the include line ahead of SAVE_CONFIG, rewriting the
        # blank lines there, before the updater ever saved a base
        self.commit(p=V1 + b"\n")
        self.live().write_bytes(V1 + b"\n[include plugins/*.cfg]\n\n" + SAVE)
        self.commit(p=V2 + b"\n")
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live().read_bytes(), V2 + b"\n[include plugins/*.cfg]\n\n" + SAVE)
        self.assertEqual(self.base(), V2 + b"\n")

    def test_missing_base_recovered_with_the_custom_include(self):
        # 10-klipper.sh adds the custom/klipper include below the plugin one
        tail = b"\n[include plugins/*.cfg]\n\n[include custom/klipper/*.cfg]\n\n"
        self.commit(p=V1 + b"\n")
        self.live().write_bytes(V1 + tail + SAVE)
        self.commit(p=V2 + b"\n")
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live().read_bytes(), V2 + tail + SAVE)
        self.assertEqual(self.base(), V2 + b"\n")

    def test_plugin_include_doesnt_hide_other_edits(self):
        self.commit(p=V1)
        mine = V1.replace(b"z: 1", b"z: 7") + b"\n[include plugins/*.cfg]\n"
        self.live().write_bytes(mine)
        self.commit(p=V2)
        self.assertEqual(self.run_merge()[1], ["p.cfg"])
        self.assertEqual(self.live().read_bytes(), mine)

    def test_missing_base_and_own_edits_left_alone(self):
        self.commit(p=V1)
        mine = V1.replace(b"z: 1", b"z: 7")
        self.live().write_bytes(mine)
        self.commit(p=V2)
        changed, conflicts = self.run_merge()
        self.assertEqual(conflicts, ["p.cfg"])
        self.assertEqual(self.live().read_bytes(), mine)

    def test_current_live_only_syncs_base(self):
        self.commit(p=V2)
        self.live().write_bytes(V2 + SAVE)
        self.assertEqual(self.run_merge(), (False, []))
        self.assertEqual(self.base(), V2)
        self.assertEqual(self.live().read_bytes(), V2 + SAVE)

    def test_migration_fixes_a_wrong_base(self):
        self.commit(p=V1)
        self.live().write_bytes(V1)
        self.commit(p=V2)
        # an earlier updater seeded the base from the new template: the change is lost
        b = self.config / ".opencreator-updater" / "base"
        b.mkdir(parents=True)
        (b / "p.cfg").write_bytes(V2)
        self.assertEqual(self.run_merge(), (True, []))
        self.assertEqual(self.live().read_bytes(), V2)
        u = self.updater(); u.record_success([], "abc")
        self.assertEqual((self.config / ".opencreator-updater" / "merge-version").read_text().strip(), up.MERGE_VERSION)
        self.assertEqual((self.config / ".opencreator-updater" / "applied-commit").read_text().strip(), "abc")

    def test_shallow_checkout_looks_in_full_history(self):
        self.commit(p=V1)
        self.commit(p=V1.replace(b"z: 1", b"z: 2"))
        self.commit(p=V2.replace(b"z: 1", b"z: 2"))
        shallow = self.tmp / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", self.repo.as_uri(), str(shallow)], check=True)
        self.live().write_bytes(V1)                    # matches only the first commit
        u = self.updater(repo=shallow)
        try:
            changed, conflicts = u.merge_configs(shallow / REL)
        finally:
            u.cleanup()
        self.assertEqual(conflicts, [])
        self.assertEqual(self.live().read_bytes(), V2.replace(b"z: 1", b"z: 2"))

    def test_unreachable_history_backs_off(self):
        self.commit(p=V1)
        self.commit(p=V2)
        shallow = self.tmp / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", self.repo.as_uri(), str(shallow)], check=True)
        git(shallow, "remote", "set-url", "origin", (self.tmp / "gone").as_uri())   # no network
        self.live().write_bytes(V1)                    # needs the history, which can't be fetched
        s = up.SocUpdater(config_dir=self.config, clone=shallow, ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log", model_detect=None)
        now = [1000.0]
        s._retry = up.Backoff(clock=lambda: now[0])
        applying = lambda: (self.tmp / "log").read_text().count("applying")
        self.assertFalse(s.apply(restart=False, loopscript=False))
        self.assertIn("trying again in 2 min", (self.tmp / "log").read_text())
        s.apply(restart=False, loopscript=False)       # a minute later: still waiting
        self.assertEqual(applying(), 1)
        now[0] += up.RETRY_FIRST
        s.apply(restart=False, loopscript=False)
        self.assertEqual(applying(), 2)
        self.assertIn("trying again in 4 min", (self.tmp / "log").read_text())
        self.live().write_bytes(V1 + b"# edited\n")   # changed configs: tried at once
        s.apply(restart=False, loopscript=False)
        self.assertEqual(applying(), 3)

    def test_permissions_kept(self):
        self.commit(p=V1)
        self.run_merge(); self.updater().record_success([])
        os.chmod(self.live(), 0o640)
        self.commit(p=V2)
        self.run_merge()
        self.assertEqual(stat.S_IMODE(self.live().stat().st_mode), 0o640)

    def test_conflicted_commit_restarts_once(self):
        self.commit(p=V1)
        s = up.SocUpdater(config_dir=self.config, clone=self.repo, ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log", model_detect=None)
        restarts = []
        s.restart_klipper = restarts.append
        self.assertTrue(s.apply(loopscript=False))
        self.live().write_bytes(V1.replace(b"y: 1", b"y: 9"))
        self.commit(p=V2)
        self.assertFalse(s.apply(loopscript=False))
        self.assertFalse(s.apply(loopscript=False))
        self.assertEqual(restarts, [[], ["p.cfg"]])

    def test_conflict_not_retried_until_configs_change(self):
        self.commit(p=V1)
        s = up.SocUpdater(config_dir=self.config, clone=self.repo, ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log", model_detect=None)
        self.assertTrue(s.apply(restart=False, loopscript=False))
        self.live().write_bytes(V1.replace(b"y: 1", b"y: 9"))
        self.commit(p=V2)
        self.assertFalse(s.apply(restart=False, loopscript=False))
        self.assertFalse(s.apply(restart=False, loopscript=False))
        log = (self.tmp / "log").read_text()
        self.assertEqual(log.count("applying"), 2)
        self.live().write_bytes(V2)
        self.assertTrue(s.apply(restart=False, loopscript=False))
        self.assertEqual((self.tmp / "log").read_text().count("applying"), 3)

    def test_model_file(self):
        self.commit(p=V1, **{"printer.pro": b"[heater_generic chamber_heater]\n"})
        self.run_merge(self.updater(model_detect=lambda: "Creator5"))
        self.assertNotIn(b"include", (self.config / "printer.model.cfg").read_bytes())
        (self.config / "printer.model.cfg").unlink()
        self.run_merge(self.updater(model_detect=lambda: "Creator5Pro"))
        self.assertIn(b"[include printer.pro.cfg]", (self.config / "printer.model.cfg").read_bytes())


class OverlayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_overlay_manifest(self):
        src, dest, manifest = self.tmp / "src", self.tmp / "dest", self.tmp / "m.md5"
        (src / "scripts").mkdir(parents=True)
        (src / "scripts" / "a.sh").write_text("a2")
        dest.mkdir()
        (dest / "dropped.sh").write_text("old")        # we installed it, unchanged: removed
        (dest / "edited.sh").write_text("mine")        # we installed it, user changed it: kept
        (dest / "own.sh").write_text("user's")         # never ours: kept
        manifest.write_text("%s  dropped.sh\n%s  edited.sh\n" % (up.hashlib.md5(b"old").hexdigest(),
                                                                 up.hashlib.md5(b"orig").hexdigest()))
        up.overlay_dir(src, dest, manifest)
        self.assertEqual((dest / "scripts" / "a.sh").read_text(), "a2")
        self.assertFalse((dest / "dropped.sh").exists())
        self.assertTrue((dest / "edited.sh").exists() and (dest / "own.sh").exists())
        self.assertEqual(pathlib.Path(str(manifest) + ".new").read_text(),
                         "%s  scripts/a.sh\n" % up.hashlib.md5(b"a2").hexdigest())

    def test_login_banner_linked_on_update(self):
        s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.tmp / "clone", ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log")
        (self.tmp / "etc-profile.d").mkdir()
        s.profile_link = self.tmp / "etc-profile.d" / "opencreator.sh"
        s.install_login()                                   # nothing installed yet: no link
        self.assertFalse(s.profile_link.is_symlink())
        profile = self.tmp / "oc" / "startup" / "login" / "profile.sh"
        profile.parent.mkdir(parents=True)
        profile.write_text("echo hi\\n")
        s.install_login()
        self.assertEqual(os.readlink(str(s.profile_link)), str(profile))
        s.install_login()                                   # already linked: left as is
        self.assertEqual(os.readlink(str(s.profile_link)), str(profile))

    def test_firmware_exe_not_replaced_over_stock(self):
        s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.tmp / "clone", ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log")
        s.nginx, s.firmware_exe = self.tmp / "nginx", self.tmp / "firmwareExe"
        s.api = lambda *a, **k: None
        launcher = self.tmp / "oc" / "firmware" / "firmwareExe"
        launcher.parent.mkdir(parents=True)
        launcher.write_bytes(b"#!/bin/sh\nnew\n")
        (self.tmp / "clone" / "fs" / "usr" / "data").mkdir(parents=True)
        s.firmware_exe.write_bytes(b"\x7fELF stock binary")
        s.sync_loopscript()
        self.assertEqual(s.firmware_exe.read_bytes(), b"\x7fELF stock binary")
        s.firmware_exe.write_bytes(b"#!/bin/sh\nold\n")
        s.sync_loopscript()
        self.assertEqual(s.firmware_exe.read_bytes(), b"#!/bin/sh\nnew\n")

    def test_early_hook_installed_only_where_module_folder_exists(self):
        s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.tmp / "clone", ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log")
        s.nginx, s.firmware_exe = self.tmp / "nginx", self.tmp / "firmwareExe"
        s.early_hook = self.tmp / "module" / "driver.sh"
        s.api = lambda *a, **k: None
        hook = self.tmp / "oc" / "firmware" / "driver.sh"
        hook.parent.mkdir(parents=True)
        hook.write_bytes(b"#!/bin/sh\nhook\n")
        (self.tmp / "clone" / "fs" / "usr" / "data").mkdir(parents=True)
        s.sync_loopscript()
        self.assertFalse(s.early_hook.parent.exists())      # not a printer: nothing created
        s.early_hook.parent.mkdir()
        s.sync_loopscript()
        self.assertEqual(s.early_hook.read_bytes(), b"#!/bin/sh\nhook\n")
        self.assertTrue(os.access(str(s.early_hook), os.X_OK))

    def test_grumpyscreen_languages(self):
        s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.tmp / "clone", ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log")
        s.nginx, s.firmware_exe = self.tmp / "nginx", self.tmp / "firmwareExe"
        s.grumpyscreen = self.tmp / "grumpyscreen"
        s.api = lambda *a, **k: None
        src = self.tmp / "clone" / "fs" / "usr" / "data" / "grumpyscreen" / "languages"
        src.mkdir(parents=True)
        (src / "de.json").write_text('{"name": "Deutsch"}')
        happy = src.parents[1] / "happyscreen" / "languages"
        happy.mkdir(parents=True)
        (happy / "ja-22.bin").write_bytes(b"\x00font")
        s.happyscreen = self.tmp / "happyscreen"
        s.sync_loopscript()
        self.assertFalse(s.grumpyscreen.exists())  # not installed: left alone
        s.grumpyscreen.mkdir()
        (s.grumpyscreen / "grumpyscreen").write_bytes(b"\x7fELF")
        s.sync_loopscript()
        self.assertEqual((s.grumpyscreen / "languages" / "de.json").read_text(), '{"name": "Deutsch"}')
        self.assertFalse(s.happyscreen.exists())
        s.happyscreen.mkdir()
        (s.happyscreen / "happyscreen").write_bytes(b"\x7fELF")
        s.sync_loopscript()
        self.assertEqual((s.happyscreen / "languages" / "ja-22.bin").read_bytes(), b"\x00font")

    def test_switchscreen_command_executable(self):
        # /opt/bin/oc-switchscreen links to it, so it must run by name
        s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.tmp / "clone", ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log")
        s.nginx, s.firmware_exe = self.tmp / "nginx", self.tmp / "firmwareExe"
        s.api = lambda *a, **k: None
        src = self.tmp / "clone" / "fs" / "usr" / "data" / "opencreator" / "startup" / "commands"
        src.mkdir(parents=True)
        (src / "oc-switchscreen").write_text("#!/bin/sh\n")
        os.chmod(str(src / "oc-switchscreen"), 0o644)
        s.sync_loopscript()
        self.assertTrue(os.access(str(self.tmp / "oc" / "startup" / "commands" / "oc-switchscreen"), os.X_OK))


@unittest.skipUnless(shutil.which("sh"), "needs sh")
class RestartTest(unittest.TestCase):
    """restart_klipper only logs for now; Klipper is restarted by hand."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = []
        self.u = up.Updater(self.tmp / "config", self.tmp / "repo", REL, log_path=self.tmp / "log")
        self.u.printing = lambda: False
        self.u.api = lambda path, method="GET", body=None, timeout=10: self.calls.append((path, method))

    def test_does_not_restart(self):
        self.u.restart_klipper([])
        self.assertEqual(self.calls, [])
        self.assertIn("restart Klipper to load it", (self.tmp / "log").read_text())

    def test_logs_conflicts(self):
        self.u.restart_klipper(["printer.cfg"])
        self.assertEqual(self.calls, [])
        self.assertIn("CONFLICTS in: printer.cfg", (self.tmp / "log").read_text())


class McuSyncTest(unittest.TestCase):
    """SocUpdater.sync_mcu with a stand-in oc-mcu-flash that logs what it was given."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fw = self.tmp / "clone" / up.MCU_FIRMWARE_DIR
        self.fw.mkdir(parents=True)
        self.flasher = self.tmp / "oc" / "mcu-flash" / "oc-mcu-flash"
        self.flasher.parent.mkdir(parents=True)
        self.calls = self.tmp / "calls"
        self.flash_result = "ok"
        self.state, self.versions = "standby", {}
        self.s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.tmp / "clone",
                               ocdir=self.tmp / "oc", log_path=self.tmp / "log")
        self.s.api = self.api
        self.s.live_flash = True

    def api(self, path, method="GET", body=None, timeout=10):
        if "print_stats" in path:
            return {"result": {"status": {"print_stats": {"state": self.state}}}}
        if "mcu_version" in path:
            return {"result": {"status": {mcu: {"mcu_version": self.versions.get(name)}
                                          for name, mcu in up.MCU_BOARDS.items()}}}
        return {}

    def hexes(self, version=None, **files):
        for name, data in files.items():
            (self.fw / name).write_bytes(data)
        sums = "".join("%s  %s\n" % (up.hashlib.sha256((self.fw / n).read_bytes()).hexdigest(), n)
                       for n in sorted(up.MCU_BOARDS) if (self.fw / n).is_file())
        (self.fw / "SHA256SUMS").write_text(sums)
        if version:
            (self.fw / "VERSION").write_text(version + "\n")

    def set_flasher(self, ok=True):
        names = {"eBoard.hex": "eboard", "heaterBoard.hex": "eheaterboard",
                 "levelBoard.hex": "levelboard", "mainBoardGD.hex": "mainboard"}
        lines = ["#!/bin/sh", 'ls "$1" | sort | tr "\n" " " >> "%s"; echo >> "%s"' % (self.calls, self.calls)]
        for f, board in names.items():
            lines.append('[ -f "$1/%s" ] && echo "%s: %s"' % (f, board, "flashed" if ok else "FAILED"))
        lines.append("exit %d" % (0 if ok else 1))
        self.flasher.write_text("\n".join(lines) + "\n")

    def flashed_sets(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def test_no_folder_does_nothing(self):
        shutil.rmtree(self.fw)
        self.set_flasher()
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])

    def test_checksum_mismatch_never_flashes(self):
        self.hexes(**{"eBoard.hex": b"e1"})
        (self.fw / "eBoard.hex").write_bytes(b"tampered")
        self.set_flasher()
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])

    def test_boards_already_on_version_are_only_recorded(self):
        self.hexes("abc", **{"eBoard.hex": b"e1", "mainBoardGD.hex": b"m1"})
        self.versions = {"eBoard.hex": "abc", "mainBoardGD.hex": "old"}
        self.set_flasher()
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), ["mainBoardGD.hex "])
        self.s.sync_mcu()
        self.assertEqual(len(self.flashed_sets()), 1)

    def test_only_changed_boards_flash(self):
        self.hexes(**{"eBoard.hex": b"e1", "levelBoard.hex": b"l1"})
        self.set_flasher()
        self.s.sync_mcu()
        self.hexes(**{"levelBoard.hex": b"l2"})
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), ["eBoard.hex levelBoard.hex ", "levelBoard.hex "])

    def test_failure_is_not_retried_until_the_files_change(self):
        self.hexes(**{"heaterBoard.hex": b"h1"})
        self.set_flasher(ok=False)
        self.s.sync_mcu()
        self.s.sync_mcu()
        self.assertEqual(len(self.flashed_sets()), 1)
        self.set_flasher()
        self.hexes(**{"heaterBoard.hex": b"h2"})
        self.s.sync_mcu()
        self.assertEqual(len(self.flashed_sets()), 2)
        self.assertFalse((self.s.state / "mcu-failed").exists())

    def stock_tools(self):
        control = self.tmp / "control" / "2.0.8"
        control.mkdir(parents=True)
        for tool in ("IAPCommand", "ISPCommand"):
            (control / tool).write_text("#!/bin/sh\n")
        self.s.control = control.parent

    def test_failed_boards_are_staged_for_startup(self):
        self.hexes(**{"eBoard.hex": b"e1", "heaterBoard.hex": b"h1"})
        self.flasher.write_text('#!/bin/sh\necho "eboard: flashed"\necho "eheaterboard: FAILED"\nexit 1\n')
        self.stock_tools()
        self.s.sync_mcu()
        pending = self.tmp / "oc" / "mcu-flash-pending"
        self.assertEqual(sorted(p.name for p in pending.iterdir()),
                         ["IAPCommand", "ISPCommand", "SHA256SUMS", "flash.sh", "heaterBoard.hex"])
        self.assertIn("heaterBoard.hex", (pending / "SHA256SUMS").read_text())
        self.assertIn("mcu-flash-pending", (pending / "flash.sh").read_text())

    def test_installer_pending_flash_is_left_alone(self):
        self.hexes(**{"eBoard.hex": b"e1"})
        self.set_flasher(ok=False)
        self.stock_tools()
        pending = self.tmp / "oc" / "mcu-flash-pending"
        pending.mkdir(parents=True)
        (pending / "flash.sh").write_text("installer\n")
        self.s.sync_mcu()
        self.assertEqual((pending / "flash.sh").read_text(), "installer\n")
        self.assertFalse((pending / "eBoard.hex").exists())
        # Nor flashed live while the power-on flash is queued
        self.assertEqual(self.flashed_sets(), [])

    def test_stock_kernel_queues_for_power_on(self):
        self.hexes(**{"eBoard.hex": b"e1", "mainBoardGD.hex": b"m1"})
        self.set_flasher()
        self.stock_tools()
        self.s.live_flash = False
        self.s.sync_mcu()
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])
        pending = self.tmp / "oc" / "mcu-flash-pending"
        self.assertEqual(sorted(p.name for p in pending.iterdir()),
                         ["IAPCommand", "ISPCommand", "SHA256SUMS", "eBoard.hex",
                          "flash.sh", "mainBoardGD.hex"])
        self.assertEqual((self.tmp / "log").read_text().count("staged for flashing"), 1)
        # The power-on flash clears the folder: the same files aren't queued again
        shutil.rmtree(pending)
        self.s.sync_mcu()
        self.assertFalse(pending.exists())
        self.hexes(**{"eBoard.hex": b"e2"})
        self.s.sync_mcu()
        self.assertTrue((pending / "flash.sh").exists())

    def test_not_during_a_print(self):
        self.hexes(**{"eBoard.hex": b"e1"})
        self.set_flasher()
        self.state = "printing"
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])
        self.state = "standby"
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), ["eBoard.hex "])

    def test_unavailable_status_defers_then_retries(self):
        self.hexes(**{"eBoard.hex": b"e1"})
        self.set_flasher()
        real_api = self.s.api
        def unavailable(path, method="GET", body=None, timeout=10):
            if "print_stats" in path:
                raise TimeoutError("Moonraker unavailable")
            return real_api(path, method, body, timeout)
        self.s.api = unavailable
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])
        self.assertIn("deferring updates", (self.tmp / "log").read_text())
        self.s.api = real_api
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), ["eBoard.hex "])

    def test_malformed_status_defers_then_retries(self):
        self.hexes(**{"eBoard.hex": b"e1"})
        self.set_flasher()
        real_api = self.s.api
        def malformed(path, method="GET", body=None, timeout=10):
            if "print_stats" in path:
                return {"result": {"status": {}}}
            return real_api(path, method, body, timeout)
        self.s.api = malformed
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])
        self.s.api = real_api
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), ["eBoard.hex "])

    def test_unknown_state_defers(self):
        self.hexes(**{"eBoard.hex": b"e1"})
        self.set_flasher()
        self.state = "restarting"
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])

    def test_hot_heater_defers_while_idle(self):
        self.hexes(**{"eBoard.hex": b"e1"})
        self.set_flasher()
        target = {"heater_bed": 80.0}
        real_api = self.s.api
        def heaters(path, method="GET", body=None, timeout=10):
            if "print_stats" in path:
                return {"result": {"status": {"print_stats": {"state": "standby"},
                                              "heaters": {"available_heaters": ["extruder", "heater_bed"]}}}}
            if "=target" in path:
                return {"result": {"status": {"extruder": {"target": 0.0},
                                              "heater_bed": {"target": target["heater_bed"]}}}}
            return real_api(path, method, body, timeout)
        self.s.api = heaters
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), [])
        self.assertTrue(self.s._busy)
        target["heater_bed"] = 0.0
        self.s.sync_mcu()
        self.assertEqual(self.flashed_sets(), ["eBoard.hex "])

    def test_save_variables_writes_dont_retry_a_conflict(self):
        cfg = self.tmp / "config"
        cfg.mkdir(exist_ok=True)
        (cfg / "printer.cfg").write_text("[printer]\n")
        before = self.s.config_state()
        (cfg / up.KLIPPY_WRITTEN[0]).write_text("[Variables]\nx = 1\n")
        self.assertEqual(self.s.config_state(), before)
        (cfg / "printer.cfg").write_text("[printer]\nfixed: 1\n")
        self.assertNotEqual(self.s.config_state(), before)


@unittest.skipUnless(shutil.which("git"), "needs git")
class KalicoSyncTest(unittest.TestCase):
    """SocUpdater.sync_kalico: a shallow Kalico clone follows its branch, once per fs commit."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.upstream, self.fs = self.tmp / "kalico-upstream", self.tmp / "clone"
        for repo in (self.upstream, self.fs):
            repo.mkdir()
            git(repo, "init", "-q", "-b", "something")
            (repo / "f").write_text("1")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", "one")
        self.kalico = self.tmp / "kalico"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", "something", self.upstream.as_uri(),
                        str(self.kalico)], check=True)
        self.state = "standby"
        self.s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.fs, ocdir=self.tmp / "oc",
                               log_path=self.tmp / "log")
        self.s.klipper = self.kalico
        self.s.printing = lambda: self.state == "printing"

    def advance(self, repo):
        (repo / "f").write_text(str(int((repo / "f").read_text()) + 1))
        git(repo, "commit", "-q", "-am", "next")

    def kalico_file(self):
        return (self.kalico / "f").read_text()

    def test_follows_the_branch_once_per_fs_commit(self):
        self.advance(self.upstream)
        self.s.sync_kalico()
        self.assertEqual(self.kalico_file(), "2")
        self.advance(self.upstream)
        self.s.sync_kalico()                    # same fs commit: left alone
        self.assertEqual(self.kalico_file(), "2")
        self.advance(self.fs)
        self.s.sync_kalico()
        self.assertEqual(self.kalico_file(), "3")

    def test_waits_while_printing(self):
        self.advance(self.upstream)
        self.state = "printing"
        self.s.sync_kalico()
        self.assertEqual(self.kalico_file(), "1")
        self.state = "standby"
        self.s.sync_kalico()
        self.assertEqual(self.kalico_file(), "2")

    def test_failed_fetch_backs_off(self):
        self.advance(self.upstream)
        good = self.upstream.as_uri()
        git(self.kalico, "remote", "set-url", "origin", (self.tmp / "gone").as_uri())
        now = [1000.0]
        self.s._kalico_retry = up.Backoff(clock=lambda: now[0])
        tries = lambda: (self.tmp / "log").read_text().count("Kalico: not updated")
        self.s.sync_kalico()
        self.s.sync_kalico()                    # right after: not tried again
        self.assertEqual(tries(), 1)
        now[0] += up.RETRY_FIRST
        git(self.kalico, "remote", "set-url", "origin", good)
        self.s.sync_kalico()
        self.assertEqual(self.kalico_file(), "2")

    def test_local_changes_are_kept(self):
        self.advance(self.upstream)
        (self.kalico / "f").write_text("mine")
        self.s.sync_kalico()
        self.assertEqual(self.kalico_file(), "mine")


class NetworkTest(unittest.TestCase):
    """Network git commands time out; failed network steps back off."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_backoff_doubles_up_to_the_most_and_resets(self):
        now = [0.0]
        b = up.Backoff(clock=lambda: now[0])
        self.assertTrue(b.ready("a"))
        waits = [b.failed("a") for _ in range(12)]
        self.assertEqual(waits[:3], [up.RETRY_FIRST, 2 * up.RETRY_FIRST, 4 * up.RETRY_FIRST])
        self.assertEqual(waits[-1], up.RETRY_MOST)
        self.assertFalse(b.ready("a"))
        self.assertTrue(b.ready("b"))                  # something new: at once
        now[0] += up.RETRY_MOST
        self.assertTrue(b.ready("a"))
        self.assertEqual(b.failed("b"), up.RETRY_FIRST)
        b.succeeded()
        self.assertTrue(b.ready("b"))

    @unittest.skipUnless(shutil.which("sh"), "needs sh")
    def test_git_that_hangs_is_stopped(self):
        fake = self.tmp / "bin"
        fake.mkdir()
        (fake / "git").write_text("#!/bin/sh\nsleep 30 &\nwait\n")   # with a child, like git-remote-https
        os.chmod(str(fake / "git"), 0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = "%s:%s" % (fake, old)
        self.addCleanup(os.environ.__setitem__, "PATH", old)
        u = up.Updater(self.tmp / "config", self.tmp, REL, log_path=self.tmp / "log")
        start = up.time.monotonic()
        with self.assertRaisesRegex(up.UpdateError, "no answer within 1 s"):
            u.git("fetch", timeout=1)
        self.assertLess(up.time.monotonic() - start, 10)


class TunneledSyncTest(unittest.TestCase):
    """SocUpdater.sync_tunneled (oc-tunneled): OpenCreator's folders only, never the configs."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fs = self.tmp / "clone"
        tun = self.fs / "fs" / "usr" / "data" / "opencreator" / "tunneled"
        tun.mkdir(parents=True)
        (tun / "tunneled.sh").write_text("new\n")
        (tun / "oc-tunneled").write_text("new\n")
        cfg = self.fs / "fs" / "usr" / "data" / "config"
        cfg.mkdir(parents=True)
        (cfg / "printer.cfg").write_text("[printer]\n")
        git(self.fs, "init", "-q", "-b", "main")
        git(self.fs, "add", "-A")
        git(self.fs, "commit", "-q", "-m", "one")
        self.oc = self.tmp / "oc"
        (self.oc / "tunneled").mkdir(parents=True)
        (self.oc / "tunneled" / "tunneled.sh").write_text("old\n")
        os.chmod(str(self.oc / "tunneled" / "tunneled.sh"), 0o755)
        self.s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.fs, ocdir=self.oc,
                               log_path=self.tmp / "log")

    def test_updates_folders_not_configs(self):
        self.assertTrue(self.s.sync_tunneled())
        sh = self.oc / "tunneled" / "tunneled.sh"
        self.assertEqual(sh.read_text(), "new\n")
        self.assertTrue(os.access(str(sh), os.X_OK))
        self.assertTrue(os.access(str(self.oc / "tunneled" / "oc-tunneled"), os.X_OK))
        self.assertFalse((self.tmp / "config").exists())
        self.assertEqual((self.oc / ".loopscript-commit").read_text().strip(), subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(self.fs), text=True).strip())

    # ---- MCU firmware, queued for the next power-on
    NAMES = ("eBoard.hex", "heaterBoard.hex", "levelBoard.hex", "mainBoardGD.hex")

    def firmware(self, version, **files):
        fw = self.fs / up.MCU_FIRMWARE_DIR
        fw.mkdir(exist_ok=True)
        for n in self.NAMES:
            (fw / n).write_bytes(files.get(n.split(".")[0], b"first"))
        (fw / "SHA256SUMS").write_text("".join("%s  %s\n" % (up.sha256(fw / n), n) for n in self.NAMES))
        (fw / "VERSION").write_text(version + "\n")
        self.s.control = self.tmp / "control"
        for tool in ("IAPCommand", "ISPCommand"):
            path = self.s.control / "1.3.0" / tool
            path.parent.mkdir(parents=True, exist_ok=True)
            # stand-in: flashes unless FAIL names the file
            path.write_text('#!/bin/sh\necho "$1 $2" >> "%s"\n[ "$1" = "$FAIL" ] || echo sendFileSuccessful\n'
                            % (self.tmp / "flashes").as_posix())

    def marker(self, commit):
        (self.oc / "mcu-firmware.commit").write_text(commit + "\n1.3.0 0\n")

    def queued(self):
        pending = self.oc / "mcu-flash-pending"
        return sorted(p.name for p in pending.glob("*.hex")) if (pending / "flash.sh").exists() else []

    def run_logged(self, **kw):
        (self.tmp / "log").write_text("")
        self.assertTrue(self.s.sync_tunneled(**kw))
        return (self.tmp / "log").read_text()

    def power_on(self, fail=""):
        """tunneled.sh's part: run the queued script, on this test's folders."""
        script = self.oc / "mcu-flash-pending" / "flash.sh"
        text = script.read_text().replace("/usr/data/opencreator", self.oc.as_posix())
        text = text.replace("/usr/data/logs", self.tmp.as_posix()).replace("/tmp/oc-mcu", (self.tmp / "t").as_posix())
        script.write_text(text)
        (self.tmp / "flashes").write_text("")
        subprocess.run(["sh", str(script)], check=True, env=dict(os.environ, FAIL=fail))
        return [line.split()[0] for line in (self.tmp / "flashes").read_text().splitlines()]

    def test_no_firmware_folder_is_fine(self):
        self.assertNotIn("MCU", self.run_logged())

    def test_firmware_the_installer_flashed_isnt_flashed_again(self):
        self.firmware("abc123def")
        self.marker("abc123def4567890")
        self.assertIn("already up to date", self.run_logged())
        self.assertEqual(self.queued(), [])

    def test_unknown_firmware_flashes_every_board(self):
        self.firmware("abc123def")
        self.assertIn("switch the printer off and on", self.run_logged())
        self.assertEqual(self.queued(), sorted(self.NAMES))

    def test_no_mcu(self):
        self.firmware("abc123def")
        self.assertNotIn("MCU", self.run_logged(mcu=False))
        self.assertEqual(self.queued(), [])

    @unittest.skipUnless(os.name == "posix", "runs the power-on script")
    def test_only_changed_boards_after_the_first_flash(self):
        self.marker("0ld0ld0ld")
        self.firmware("abc123def")
        self.run_logged()
        self.assertIn("still waiting", self.run_logged())
        self.assertEqual(self.power_on(), list(self.NAMES))
        self.assertEqual(self.queued(), [])
        self.assertIn("already up to date", self.run_logged())
        self.firmware("fed321cba", mainBoardGD=b"second")
        self.run_logged()
        self.assertEqual(self.queued(), ["mainBoardGD.hex"])
        self.assertEqual(self.power_on(), ["mainBoardGD.hex"])
        self.assertIn("already up to date", self.run_logged())

    @unittest.skipUnless(os.name == "posix", "runs the power-on script")
    def test_a_board_that_failed_is_tried_again(self):
        self.firmware("abc123def")
        self.run_logged()
        self.assertEqual(self.power_on("levelBoard.hex").count("levelBoard.hex"), 3)
        # still queued, now for the one that's left, and that was the first try
        self.assertIn("still waiting", self.run_logged())
        self.assertEqual(self.queued(), ["levelBoard.hex"])
        for _ in range(3):
            self.power_on("levelBoard.hex")
        self.assertEqual(self.queued(), [])         # gave up after 3 boots
        self.assertIn("the last flash failed", self.run_logged())
        self.assertEqual(self.power_on(), ["levelBoard.hex"])
        self.assertIn("already up to date", self.run_logged())

    @unittest.skipUnless(os.name == "posix", "runs the power-on script")
    def test_the_next_power_on_only_flashes_what_failed(self):
        self.firmware("abc123def")
        self.run_logged()
        self.power_on("levelBoard.hex")
        self.assertEqual(self.queued(), ["levelBoard.hex"])
        self.assertEqual(self.power_on(), ["levelBoard.hex"])
        self.assertFalse((self.oc / "mcu-flash-pending").exists())
        self.assertIn("already up to date", self.run_logged())

    @unittest.skipUnless(os.name == "posix", "runs the power-on script")
    def test_the_installer_flashing_drops_the_records(self):
        self.firmware("abc123def")
        self.run_logged()
        self.power_on()
        self.marker("somethingelse")
        self.run_logged()
        self.assertEqual(self.queued(), sorted(self.NAMES))

    def test_newer_firmware_replaces_what_is_queued(self):
        self.firmware("abc123def")
        self.run_logged()
        self.firmware("fed321cba", eBoard=b"second")
        self.run_logged()
        self.assertEqual((self.oc / "mcu-flash-pending" / "eBoard.hex").read_bytes(), b"second")

    def test_the_installers_queued_flash_is_left_alone(self):
        self.firmware("abc123def")
        pending = self.oc / "mcu-flash-pending"
        pending.mkdir()
        (pending / "flash.sh").write_text("installer\n")
        self.assertIn("run oc-tunneled again", self.run_logged())
        self.assertEqual((pending / "flash.sh").read_text(), "installer\n")

    def test_damaged_firmware_isnt_queued(self):
        self.firmware("abc123def")
        (self.fs / up.MCU_FIRMWARE_DIR / "eBoard.hex").write_bytes(b"damaged")
        self.assertIn("doesn't match", self.run_logged())
        self.assertEqual(self.queued(), [])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("git"), "needs git")
class UpdateModeTest(unittest.TestCase):
    """updates.conf (off, manual, auto) and OC_UPDATE's request file, through tick()."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.tmp))
        self.repo, self.config = self.tmp / "repo", self.tmp / "config"
        self.config.mkdir()
        (self.repo / REL).mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        self.commit(V1)
        self.s = up.SocUpdater(config_dir=self.config, clone=self.repo, ocdir=self.tmp / "oc",
                               log_path=self.tmp / "log", model_detect=None)
        self.s.request_file = self.tmp / "request"
        self.state = "standby"
        self.console, self.passes = [], []
        self.s.printing = lambda: self.state not in ("standby", "complete", "cancelled", "error")
        self.s.api = lambda path, method="GET", body=None, timeout=10: \
            self.console.append(body["script"]) if body else None
        real = self.s.update_pass
        self.s.update_pass = lambda *a, **k: (self.passes.append(1), real(*a, **k))[1]
        self.s.sync_kalico = lambda: None
        self.s.sync_mcu = lambda: None
        self.s.restart_klipper = lambda conflicts: None

    def commit(self, data):
        (self.repo / REL / "p.cfg").write_bytes(data)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "c")

    def set_mode(self, text):
        (self.config / "updates.conf").write_text(text)

    def log(self):
        return (self.tmp / "log").read_text()

    def test_missing_file_is_written_and_means_auto(self):
        self.assertEqual(self.s.mode(), "auto")
        self.assertIn("mode: auto", (self.config / "updates.conf").read_text())
        self.assertNotIn("no mode set", self.log())

    def test_no_mode_is_auto(self):
        for text in ("mode:\n", "# nothing\n", ""):
            self.set_mode(text)
            self.assertEqual(self.s.mode(), "auto", text)

    def test_unknown_value_is_manual(self):
        for text, want in (("mode: yes\n", "manual"), ("mode: manaul\n", "manual"),
                           ("mode = AUTO\n", "auto"), ("  mode: Off\n", "off")):
            self.set_mode(text)
            self.assertEqual(self.s.mode(), want, text)
        self.assertIn("'yes' isn't off, manual or auto", self.log())

    def test_off_does_nothing(self):
        self.set_mode("mode: off\n")
        self.s.git = lambda *a, **k: self.fail("git called in off mode: %s" % (a,))
        self.s.tick()
        self.s.tick()
        self.assertEqual(self.passes, [])
        self.assertFalse((self.config / "p.cfg").exists())
        self.assertEqual(self.console, [])

    def test_manual_announces_once_and_applies_nothing(self):
        self.set_mode("mode: manual\n")
        self.s.tick()
        self.s.tick()
        self.assertEqual(self.passes, [])
        self.assertFalse((self.config / "p.cfg").exists())
        self.assertEqual(len(self.console), 1)
        self.assertIn("Run OC_UPDATE", self.console[0])
        self.commit(V2)                                     # a newer download: told again
        self.s.tick()
        self.assertEqual(len(self.console), 2)

    def test_request_applies_once(self):
        self.set_mode("mode: manual\n")
        self.s.request_file.write_text("1")
        self.s.tick()
        self.assertEqual(self.passes, [1])
        self.assertEqual((self.config / "p.cfg").read_bytes(), V1)
        self.assertFalse(self.s.request_file.exists())
        self.assertTrue(any("OC_UPDATE: done" in c for c in self.console))
        self.s.tick()                                       # applied, no new request: nothing
        self.assertEqual(self.passes, [1])
        self.assertFalse(any("Run OC_UPDATE" in c for c in self.console))

    def test_request_while_printing_is_refused(self):
        self.set_mode("mode: manual\n")
        self.state = "printing"
        self.s.request_file.write_text("1")
        self.s.tick()
        self.assertEqual(self.passes, [])
        self.assertFalse(self.s.request_file.exists())      # not left to fire mid-print later
        self.assertTrue(any("not while printing" in c and "TYPE=error" in c for c in self.console))

    def test_request_force_commit_overwrites_changed_file(self):
        self.set_mode("mode: manual\n")
        edited = V1.replace(b"x: 1", b"x: 9") + SAVE
        (self.config / "p.cfg").write_bytes(edited)
        self.commit(V2)
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(self.repo), check=True,
                             stdout=subprocess.PIPE, text=True).stdout.strip()
        self.s.request_file.write_text("1\n%s\n" % sha)
        self.s.tick()
        self.assertEqual(self.passes, [1])
        self.assertEqual((self.config / "p.cfg").read_bytes(), V2 + b"\n" + SAVE)
        self.assertEqual((self.config / "p.cfg.mine").read_bytes(), edited)
        self.assertIn("FORCE update", self.log())
        self.assertTrue(any("OC_UPDATE: done" in c for c in self.console))

    def test_request_force_all_resets_config_and_keeps_calibration(self):
        self.set_mode("mode: manual\n")
        edited = V1.replace(b"x: 1", b"x: 9") + SAVE
        (self.config / "p.cfg").write_bytes(edited)
        self.s.request_file.write_text("1\nall\n")       # template V1 is unchanged
        self.s.tick()
        self.assertEqual(self.passes, [1])
        self.assertEqual((self.config / "p.cfg").read_bytes(), V1 + b"\n" + SAVE)
        self.assertEqual((self.config / "p.cfg.mine").read_bytes(), edited)
        self.assertIn("forced overwrite for configs: all defaults", self.log())
        self.assertTrue(any("OC_UPDATE: done" in c for c in self.console))

    def test_request_bad_force_commit_is_refused_before_applying(self):
        self.set_mode("mode: manual\n")
        self.commit(V2)
        self.s.request_file.write_text("1\nnot-a-hash\n")
        self.s.tick()
        self.assertEqual(self.passes, [])
        self.assertFalse((self.config / "p.cfg").exists())
        self.assertTrue(any("invalid commit hash" in c and "TYPE=error" in c for c in self.console))

    def test_request_refused_when_off(self):
        self.set_mode("mode: off\n")
        self.s.request_file.write_text("1")
        self.s.tick()
        self.assertEqual(self.passes, [])
        self.assertTrue(any("updates are off" in c for c in self.console))

    def test_request_retries_a_conflicted_merge(self):
        self.set_mode("mode: manual\n")
        self.s.request_file.write_text("1")
        self.s.tick()
        (self.config / "p.cfg").write_bytes(V1.replace(b"y: 1", b"y: 9"))
        self.commit(V2)
        self.s.request_file.write_text("1")
        self.s.tick()
        self.assertTrue(any("finished with problems" in c for c in self.console))
        self.s.request_file.write_text("1")
        self.s.tick()                                       # asked again: merged again, not skipped
        self.assertEqual(self.log().count("applying"), 3)

    def test_request_retries_a_network_failure_at_once(self):
        self.set_mode("mode: manual\n")
        self.s._retry.failed((self.s.head(), self.s.config_state()))   # waiting after a failure
        self.s.request_file.write_text("1")
        self.s.tick()
        self.assertEqual((self.config / "p.cfg").read_bytes(), V1)
        self.assertTrue(any("OC_UPDATE: done" in c for c in self.console))

    def test_auto_applies_every_tick(self):
        self.set_mode("mode: auto\n")
        self.s.tick()
        self.assertEqual((self.config / "p.cfg").read_bytes(), V1)
        self.s.tick()
        self.assertEqual(self.passes, [1, 1])

    def test_tick_state_carries_over_to_the_next_process(self):
        self.set_mode("mode: auto\n")
        self.s.state_file = self.tmp / "state"
        key = (self.s.head(), self.s.config_state())
        self.s._retry.failed(key)                           # a merge that failed on the network
        self.s.save_state()
        due = json.loads(self.s.state_file.read_text())["due"]
        self.assertGreaterEqual(due, up.uptime() + up.RETRY_FIRST - 1)
        nxt = up.SocUpdater(config_dir=self.config, clone=self.repo, ocdir=self.tmp / "oc",
                            log_path=self.tmp / "log", model_detect=None, state_file=self.s.state_file)
        nxt.request_file = self.s.request_file
        nxt.api = self.s.api
        nxt.sync_kalico = nxt.sync_mcu = lambda: None
        nxt.run_tick()                                      # still backing off: nothing merged
        self.assertFalse((self.config / "p.cfg").exists())
        self.assertFalse(nxt._retry.ready(key))

    def test_update_command_executable(self):
        s = up.SocUpdater(config_dir=self.tmp / "c2", clone=self.tmp / "clone", ocdir=self.tmp / "oc",
                          log_path=self.tmp / "log")
        s.nginx, s.firmware_exe = self.tmp / "nginx", self.tmp / "firmwareExe"
        s.api = lambda *a, **k: None
        src = self.tmp / "clone" / "fs" / "usr" / "data" / "opencreator" / "startup" / "commands"
        src.mkdir(parents=True)
        (src / "oc-update").write_text("#!/bin/sh\n")
        os.chmod(str(src / "oc-update"), 0o644)
        s.sync_loopscript()
        self.assertTrue(os.access(str(self.tmp / "oc" / "startup" / "commands" / "oc-update"), os.X_OK))
