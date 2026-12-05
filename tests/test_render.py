import tempfile, unittest, shutil
from pathlib import Path
from PIL import Image
from theatrum import render, save, run, duration, read
@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg unavailable")
class RenderTest(unittest.TestCase):
    def test_render_two_shots(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/"images").mkdir();(p/"audio").mkdir()
            for i,color in [(1,"#8e725e"),(2,"#302b27")]:
                Image.new("RGB",(640,480),color).save(p/"images"/f"shot-{i:03}.png")
            audio=p/"audio"/"000.mp3"
            run("ffmpeg","-hide_banner","-loglevel","error","-y","-f","lavfi","-i","sine=frequency=440:duration=2","-c:a","libmp3lame",audio)
            save(p/"timeline.json",{"duration":duration(audio),"cues":[{"start":0,"end":0.9,"shot":1,"text":"First line.","speaker":"A"},{"start":1,"end":1.9,"shot":2,"text":"Second line.","speaker":"B"}]})
            render({"title":"Test","author":"Fixture","year":1916},{},p,None)
            self.assertTrue((p/"film.mp4").stat().st_size>1000)
            self.assertIn("00:00:04,000",(p/"captions.srt").read_text())
            self.assertAlmostEqual(read(p/"render-report.json")["duration_seconds"],10,delta=0.75)
