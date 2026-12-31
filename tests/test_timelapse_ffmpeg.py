"""timelapse-ffmpeg.sh renders with lighter settings than Moonraker Timelapse asks
for, and 20-msmr.sh puts it where Timelapse looks for ffmpeg.

Runs copies of the scripts with their paths pointed at a temp folder, and a fake
ffmpeg that prints its arguments."""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

STARTUP = pathlib.Path(__file__).resolve().parent.parent / "fs/usr/data/opencreator/startup"
# what timelapse.py runs, with a space in the print's name
RENDER = ["-r", "30", "-i", "/frames/frame%6d.jpg", "-threads", "2", "-g", "5", "-crf", "23",
          "-vcodec", "libx264", "-pix_fmt", "yuv420p", "-an", "/frames/my print.mp4", "-y"]


class TimelapseFfmpeg(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def render(self, args):
        (self.root / "ff/bin").mkdir(parents=True)
        ffmpeg = self.root / "ff/bin/ffmpeg"
        ffmpeg.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        ffmpeg.chmod(0o755)
        text, n = re.subn(r"^FF=\S+", "FF=%s" % (self.root / "ff"),
                          (STARTUP / "timelapse-ffmpeg.sh").read_text(), flags=re.M)
        self.assertEqual(n, 1)
        script = self.root / "wrapper"
        script.write_text(text)
        return subprocess.run(["sh", str(script), *args], check=True, capture_output=True,
                              text=True).stdout.splitlines()

    def test_renders_with_lighter_settings(self):
        self.assertEqual(self.render(RENDER), [
            "-r", "30", "-i", "/frames/frame%6d.jpg", "-threads", "1", "-g", "5", "-crf", "23",
            "-vcodec", "libx264", "-preset", "superfast", "-bf", "0", "-pix_fmt", "yuv420p", "-an",
            "/frames/my print.mp4", "-y"])

    def test_preview_image_command_is_unchanged(self):
        # the preview image's rotation
        args = ["-i", "/out/my print.jpg", "-vf", "hflip,vflip", "-an", "/out/my print.jpg", "-y"]
        self.assertEqual(self.render(args), args)

    def install(self, existing):
        text = (STARTUP / "scripts/20-msmr.sh").read_text()
        block = re.search(r"^FFMPEG_WRAPPER=.*?^fi$", text, re.M | re.S).group()
        target = self.root / "ffmpeg"
        if existing is not None:
            target.write_text(existing)
        block = re.sub(r"^FFMPEG_WRAPPER=\S+", "FFMPEG_WRAPPER=%s" % (STARTUP / "timelapse-ffmpeg.sh"), block)
        block = re.sub(r"^TIMELAPSE_FFMPEG=\S+", "TIMELAPSE_FFMPEG=%s" % target, block, flags=re.M)
        subprocess.run(["sh", "-c", block], check=True)
        return target

    def test_installers_wrapper_is_replaced(self):
        target = self.install("#!/bin/sh\nexec nice -n 19 /opt/bin/ffmpeg \"$@\"\n")
        self.assertEqual(target.read_bytes(), (STARTUP / "timelapse-ffmpeg.sh").read_bytes())
        self.assertTrue(target.stat().st_mode & 0o100)
        self.assertFalse(target.is_symlink())

    def test_nothing_is_installed_without_timelapse(self):
        self.assertFalse(self.install(None).exists())


if __name__ == "__main__":
    unittest.main()
