"""Local, restartable production engine. Python 3.10+, FFmpeg/ffprobe."""
import argparse, base64, hashlib, json, math, os, re, shutil, subprocess, sys, textwrap
from pathlib import Path
from bs4 import BeautifulSoup
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
SPACE = re.compile(r"\s+")
DIR = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
def norm(s):
    return SPACE.sub(" ", s).strip()
def key(s):
    return re.sub(r"[^a-z0-9]+","",s.lower())
def save(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp=p.with_suffix(p.suffix+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(p)
def read(p):
    return json.loads(p.read_text(encoding="utf-8"))
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def run(*args):
    subprocess.run(list(map(str,args)),check=True)
def duration(p):
    return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",str(p)]))
def extract_html(html, title, next_title):
    soup=BeautifulSoup(html,"html.parser")
    heads=soup.find_all(re.compile("^h[1-6]$"))
    starts=[h for h in heads if key(h.get_text())==key(title)]
    if not starts: raise ValueError("Play heading not found")
    # The opening contents links are also headings. Use the heading followed by the script.
    start=starts[-1]
    result=[]
    for e in start.find_all_next(["p","h1","h2","h3","h4","h5","h6"]):
        if e.name.startswith("h") and key(e.get_text())==key(next_title): break
        if e.name=="p":
            result.append(norm(e.get_text(" ",strip=True)))
    else: raise ValueError("End of play not found")
    return "\n".join(x for x in result if x)
def parse_script(text,cast):
    pattern=re.compile(r"^("+ "|".join(re.escape(s) for s in sorted(cast,key=len,reverse=True))+r")\s*[:.]\s*(.*)$",re.I)
    names={s.upper():s for s in cast}
    rows=[]; active=None; pending=[]
    for raw in text.splitlines():
        line=norm(raw)
        if not line: continue
        m=pattern.match(line)
        if m:
            active={"id":len(rows)+1,"speaker":names[m[1].upper()],"raw":m[2],"before":pending}
            rows.append(active); pending=[]
        elif line.startswith("(") and line.endswith(")") and active:
            pending.append(line)
        elif active and key(line)!="curtain":
            if pending:
                active["raw"]+=" "+" ".join(pending)
                pending=[]
            active["raw"]+=" "+line
        else:
            pending.append(line)
    for r in rows:
        r["directions"]=r["before"]+DIR.findall(r["raw"])
        spoken=r["raw"]
        while DIR.search(spoken): spoken=DIR.sub(" ",spoken)
        r["text"]=norm(spoken)
    return [r for r in rows if r["text"]]
def import_source(cfg,out,script=None):
    p=out/"source.txt"
    if script:
        txt=Path(script).read_text(encoding="utf-8")
        if p.exists() and p.read_text()!=txt: raise ValueError("Source changed; use a new output directory")
        p.write_text(txt,encoding="utf-8")
    elif not p.exists():
        r=requests.get(cfg["source"],timeout=60);r.raise_for_status()
        txt=extract_html(r.text,cfg["source_title"],cfg["next_title"])
        p.write_text(txt,encoding="utf-8")
    return p.read_text(encoding="utf-8")
def plan(cfg,txt):
    rows=parse_script(txt,cfg["cast"])
    if not rows: raise ValueError("No dialogue; use SPEAKER: dialogue format")
    if cfg["title"]=="Trifles":
        if len(rows)<100 or not key(rows[-1]["text"]).startswith("wecallitknotit"):
            raise ValueError("Incomplete Trifles import; inspect source.txt before spending")
        if set(r["speaker"] for r in rows)!=set(cfg["cast"]):
            raise ValueError("Missing cast member")
    beats=cfg.get("beats",[])
    shots=[]; current=0; active=None
    for i,row in enumerate(rows):
        found=next((j for j,b in enumerate(beats) if key(b["anchor"]) in key(row["text"]) and j>=current),None)
        if found is not None:
            current=found+1; active=beats[found]["shot"]
        # One new composition roughly every 4 turns, with semantic inserts from the beat sheet.
        if i==0 or found is not None or i-shots[-1]["start_index"]>=4:
            desc=active or "Opening wide view of the scene."
            if found is None and i:
                desc="Natural reaction or medium close-up of the current speaker, with the ongoing dramatic context: "+desc
            shots.append({"id":len(shots)+1,"start_index":i,"description":desc,"speaker":row["speaker"]})
        row["shot"]=shots[-1]["id"]
    return {"title":cfg["title"],"source_sha256":hashlib.sha256(txt.encode()).hexdigest(),"rows":rows,"shots":shots,"characters":sum(len(x["text"]) for x in rows),"cast":list(cfg["cast"])}
def batches(rows):
    result=[]; batch=[]; count=0
    for r in rows:
        # A single extended speech is split at word boundaries without dropping words.
        parts=textwrap.wrap(r["text"],width=1600,break_long_words=False,break_on_hyphens=False)
        for part in parts:
            if batch and count+len(part)>1800:
                result.append(batch); batch=[]; count=0
            batch.append({**r,"text":part});count+=len(part)
    if batch:result.append(batch)
    return result
def checked(r):
    if not r.ok: raise RuntimeError(f"Provider HTTP {r.status_code}: {r.text[:300]}")
    return r
def choose_voices(cfg):
    override=dict(x.split("=",1) for x in os.getenv("THEATRUM_VOICES","").split(",") if "=" in x)
    headers={"xi-api-key":os.environ["ELEVENLABS_API_KEY"]}
    voices=checked(requests.get("https://api.elevenlabs.io/v1/voices",headers=headers,timeout=60)).json()["voices"]
    used=set(); result={}
    for name,role in cfg["cast"].items():
        if name in override:
            v=next((v for v in voices if v["voice_id"]==override[name]),None)
        else:
            options=[v for v in voices if v["voice_id"] not in used and v.get("labels",{}).get("gender","").lower()==role["gender"]]
            v=next((v for n in role.get("preferred",[]) for v in options if v["name"].lower()==n.lower()),None)
            if not v and options:v=sorted(options,key=lambda x:x["name"])[0]
        if not v or v["voice_id"] in used: raise ValueError("Select a distinct available voice for "+name+" using THEATRUM_VOICES")
        used.add(v["voice_id"]);result[name]={"id":v["voice_id"],"name":v["name"]}
    return result
def spend(ledger,kind,quantity,limit):
    data=read(ledger) if ledger.exists() else {}
    value=data.get(kind,0)+quantity
    if value>limit: raise RuntimeError(f"{kind} cap reached ({value} > {limit}); no request sent")
    data[kind]=value;save(ledger,data)
def generate_image(prompt,refs,path,cfg,args,ledger):
    if path.exists() and path.stat().st_size>0:return
    spend(ledger,"image_requests",1,args.max_images)
    model=os.getenv("OPENAI_IMAGE_MODEL","gpt-image-2.6-sunburst")
    body={"model":model,"prompt":prompt,"size":"1536x1024","quality":args.quality,"n":1}
    headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"]}
    if refs:
        handles=[p.open("rb") for p in refs]
        try:
            r=requests.post("https://api.openai.com/v1/images/edits",headers=headers,data=body,files=[("image[]",(p.name,h,"image/png")) for p,h in zip(refs,handles)],timeout=300)
        finally:
            for h in handles:h.close()
    else:
        r=requests.post("https://api.openai.com/v1/images/generations",headers=headers,json=body,timeout=300)
    data=checked(r).json()
    tmp=path.with_suffix(".tmp");tmp.write_bytes(base64.b64decode(data["data"][0]["b64_json"]));tmp.replace(path)
    save(path.with_suffix(".json"),{"model":model,"quality":args.quality,"prompt":prompt,"references":[p.name for p in refs],"usage":data.get("usage")})
def visuals(cfg,pl,out,args):
    d=out/"images";d.mkdir(exist_ok=True);ledger=out/"spend.json"
    style=cfg["style"]
    setting=d/"setting.png"
    generate_image(style+". Empty interior reference: "+cfg["setting"],[],setting,cfg,args,ledger)
    refs={}
    for name,role in cfg["cast"].items():
        p=d/(key(name)+".png")
        generate_image(style+". Single reference portrait, waist-up: "+role["description"]+". Plain farmhouse background.",[],p,cfg,args,ledger)
        refs[name]=p
    for shot in pl["shots"]:
        speaker=shot["speaker"]
        people=[speaker]+[n for n in cfg["cast"] if n!=speaker and ("women" in shot["description"].lower() and "MRS " in n or "men" in shot["description"].lower() and "MRS " not in n or "five" in shot["description"].lower())]
        people=list(dict.fromkeys(people))
        prompt=style+". Set continuity: "+cfg["setting"]+". Shot: "+shot["description"]+". Current speaker: "+speaker+". Cast references in order: "+ "; ".join(cfg["cast"][n]["description"] for n in people)+". Preserve faces and costumes; include only people appropriate to the shot. Keep important action within central 16:9 crop. No subtitles or lettering."
        generate_image(prompt,[setting]+[refs[n] for n in people],d/f"shot-{shot['id']:03}.png",cfg,args,ledger)
        print("Visual",shot["id"],"/",len(pl["shots"]),flush=True)
def generate_audio(cfg,pl,out,args):
    d=out/"audio";d.mkdir(exist_ok=True);ledger=out/"spend.json"
    vp=out/"voices.json"
    if not vp.exists():save(vp,choose_voices(cfg))
    voices=read(vp); all_batches=batches(pl["rows"])
    timeline=[];offset=0
    for i,b in enumerate(all_batches):
        p=d/f"{i:03}.mp3";meta=d/f"{i:03}.json"
        inputs=[{"text":r["text"],"voice_id":voices[r["speaker"]]["id"]} for r in b]
        h=digest(inputs)
        if p.exists() and meta.exists() and read(meta).get("hash")==h:
            data=read(meta)
        else:
            spend(ledger,"voice_characters",sum(len(x["text"]) for x in inputs),args.max_chars)
            r=checked(requests.post("https://api.elevenlabs.io/v1/text-to-dialogue/with-timestamps?output_format=mp3_44100_128",headers={"xi-api-key":os.environ["ELEVENLABS_API_KEY"]},json={"inputs":inputs,"model_id":"eleven_v3","language_code":"en"},timeout=300)).json()
            data={"hash":h,"segments":r["voice_segments"],"alignment":r.get("alignment")}
            p.write_bytes(base64.b64decode(r["audio_base64"]));save(meta,data)
        segments=data["segments"];length=duration(p)
        for j,row in enumerate(b):
            ss=[s for s in segments if s["dialogue_input_index"]==j]
            if not ss:raise ValueError(f"Missing voiced segment {i}:{j}; inspect provider output")
            start=min(s["start_time_seconds"] for s in ss)
            end=max(s["end_time_seconds"] for s in ss)
            if start<0 or end<=start or end>length+0.5:raise ValueError("Invalid speech timing")
            alignment=data.get("alignment") or {}
            chars=alignment.get("characters",[]);ts=alignment.get("character_start_times_seconds",[]);te=alignment.get("character_end_times_seconds",[])
            lo=min(s["character_start_index"] for s in ss);hi=max(s["character_end_index"] for s in ss)
            # Use actual character alignment when it corresponds to the source; otherwise proportionally split within actual utterance.
            aligned="".join(chars[lo:hi])
            words=row["text"].split(); cues=[]; chunk=[]
            for w in words:
                if chunk and len(" ".join(chunk+[w]))>76:cues.append(" ".join(chunk));chunk=[]
                chunk.append(w)
            if chunk:cues.append(" ".join(chunk))
            pos=0;total=len(" ".join(cues))
            for cue in cues:
                a=start+(end-start)*pos/max(1,total)
                z=start+(end-start)*(pos+len(cue))/max(1,total)
                if key(aligned)==key(row["text"]) and len(ts)==len(chars)==len(te):
                    match=aligned.find(cue,pos)
                    if match>=0 and lo+match+len(cue)-1<len(te):
                        a=ts[lo+match];z=te[lo+match+len(cue)-1]
                timeline.append({"start":offset+a,"end":offset+min(z,length),"text":cue,"shot":row["shot"],"speaker":row["speaker"]})
                pos+=len(cue)+1
        offset+=length
        print("Audio batch",i+1,"/",len(all_batches),flush=True)
    if key(" ".join(x["text"] for x in timeline))!=key(" ".join(x["text"] for x in pl["rows"])):raise ValueError("Subtitle coverage mismatch")
    save(out/"timeline.json",{"duration":offset,"cues":timeline})
def timestamp(x):
    ms=max(0,round(x*1000));s,ms=divmod(ms,1000);m,s=divmod(s,60);h,m=divmod(m,60)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"
def concat_file(paths,p):
    p.write_text("\n".join("file '"+str(x.resolve()).replace("'","'\\''")+"'" for x in paths)+"\n")
def title_card(path,heading,subheading,credit):
    from PIL import Image, ImageDraw, ImageFont
    im=Image.new("RGB",(1920,1080),"#201d1b")
    draw=ImageDraw.Draw(im)
    candidates=["/System/Library/Fonts/Supplemental/Georgia.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf","/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf"]
    font=next((p for p in candidates if Path(p).exists()),None)
    if not font:raise RuntimeError("Install Georgia, DejaVu Serif or Liberation Serif")
    def label(y,txt,size,fill):
        draw.text((960,y),txt,font=ImageFont.truetype(font,size),fill=fill,anchor="mm")
    draw.rectangle((72,72,1848,1008),outline="#8c7761",width=2)
    label(200,"THEATRUM",32,"#c7ad86")
    label(475,heading,130 if len(heading)<25 else 75,"#f0e5d1")
    label(625,subheading,46,"#f0e5d1")
    label(850,credit,26,"#c7ad86")
    im.save(path)
def slate(path,p,seconds):
    run("ffmpeg","-hide_banner","-loglevel","error","-y","-loop","1","-i",path,"-vf",f"fps=24,format=yuv420p,fade=t=in:st=0:d=0.45,fade=t=out:st={seconds-0.45}:d=0.45","-t",seconds,"-c:v","libx264","-preset","fast","-crf","19","-an",p)
def render(cfg,pl,out,args):
    tl=read(out/"timeline.json");cues=tl["cues"];total=tl["duration"];intro=4;outro=4
    srt=out/"captions.srt"
    srt.write_text("\n".join(f"{i+1}\n{timestamp(c['start']+intro)} --> {timestamp(c['end']+intro)}\n"+textwrap.fill(c["text"],42)+"\n" for i,c in enumerate(cues)),encoding="utf-8")
    a=out/"audio-list.txt";concat_file(sorted((out/"audio").glob("*.mp3")),a)
    run("ffmpeg","-hide_banner","-loglevel","error","-y","-f","concat","-safe","0","-i",a,"-f","lavfi","-i",f"anoisesrc=color=pink:amplitude=0.007:r=48000:d={total}","-filter_complex",f"[0:a]loudnorm=I=-18:TP=-1.5:LRA=9,aresample=48000,aformat=channel_layouts=stereo[voice];[1:a]lowpass=f=450,highpass=f=70,aformat=channel_layouts=stereo[room];[voice][room]amix=inputs=2:duration=first:normalize=0,adelay={intro*1000}:all=1,apad=pad_dur={outro}[mixed]","-map","[mixed]","-ar","48000","-ac","2",out/"mix.wav")
    # One composition per dramatic beat, with alternating subtle push/pull.
    segments=[]
    for c in cues:
        if not segments or segments[-1][0]!=c["shot"]:segments.append((c["shot"],c["start"]))
    segments[0]=(segments[0][0],0)
    d=out/"video";d.mkdir(exist_ok=True)
    title_card(d/"intro.png",cfg["title"],cfg["author"]+" · "+str(cfg["year"]),"An illustrated dramatic performance")
    title_card(d/"outro.png","End of the play","Original dialogue · Public domain","AI-assisted voices and illustrations")
    slate(d/"intro.png",d/"intro.mp4",intro)
    slate(d/"outro.png",d/"outro.mp4",outro)
    clips=[d/"intro.mp4"];fps=24; previous=0
    for i,(sid,start) in enumerate(segments):
        end=segments[i+1][1] if i+1<len(segments) else total
        target=round(end*fps);frames=max(1,target-previous);previous+=frames
        p=d/f"{i:03}.mp4";clips.append(p)
        zoom=f"1+0.06*on/{frames}" if i%2==0 else f"1.06-0.06*on/{frames}"
        filt=f"scale=3840:2160:force_original_aspect_ratio=increase,crop=3840:2160,zoompan=z='{zoom}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s=1920x1080:fps={fps},format=yuv420p"
        run("ffmpeg","-hide_banner","-loglevel","error","-y","-i",out/"images"/f"shot-{sid:03}.png","-vf",filt,"-frames:v",frames,"-c:v","libx264","-preset","fast","-crf","19","-an",p)
    clips.append(d/"outro.mp4")
    v=out/"video-list.txt";concat_file(clips,v)
    run("ffmpeg","-hide_banner","-loglevel","error","-y","-f","concat","-safe","0","-i",v,"-i",out/"mix.wav","-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-b:a","192k","-shortest","-movflags","+faststart",out/"master.mp4")
    # Burn readable subtitles into the screening copy; retain separate SRT and clean master.
    run("ffmpeg","-hide_banner","-loglevel","error","-y","-i",out/"master.mp4","-vf","subtitles=captions.srt:force_style='FontSize=22,Outline=2,Shadow=1,MarginV=24'","-c:v","libx264","-preset","fast","-crf","19","-c:a","copy","-movflags","+faststart",out/"film.mp4") if Path.cwd()==out else burn(out)
    expected=total+intro+outro
    actual=duration(out/"film.mp4")
    if abs(actual-expected)>0.75:raise RuntimeError(f"Render duration mismatch: {actual:.2f}s vs {expected:.2f}s")
    save(out/"render-report.json",{"duration_seconds":actual,"expected_duration_seconds":expected,"caption_count":len(cues),"shot_count":len(segments),"requires_artistic_review":True})
    print("Rendered",out/"film.mp4",flush=True)
def burn(out):
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-i","master.mp4","-vf","subtitles=captions.srt:force_style='FontSize=22,Outline=2,Shadow=1,MarginV=24'","-c:v","libx264","-preset","fast","-crf","19","-c:a","copy","-movflags","+faststart","film.mp4"],cwd=out,check=True)
def upload(cfg,out,privacy):
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    receipt=out/"youtube.json"
    if receipt.exists():print(read(receipt)["url"]);return
    if not (out/"film.mp4").exists():raise ValueError("Render and review the film first")
    scope=["https://www.googleapis.com/auth/youtube.upload"]
    token=ROOT/"youtube-token.json"
    creds=Credentials.from_authorized_user_file(str(token),scope) if token.exists() else None
    if creds and creds.expired and creds.refresh_token:creds.refresh(Request())
    if not creds or not creds.valid:
        creds=InstalledAppFlow.from_client_secrets_file(str(ROOT/"client_secrets.json"),scope).run_local_server(port=0)
    token.write_text(creds.to_json());token.chmod(0o600)
    yt=build("youtube","v3",credentials=creds)
    body={"snippet":{"title":f"{cfg['title']} ({cfg['year']}) — {cfg['author']} | Theatrum","description":f"An AI-assisted illustrated performance of {cfg['author']}'s public-domain play. Original dialogue from {cfg['source']}. Synthetic voices and AI-generated illustrations. Noncommercial artistic project.","categoryId":"24"},"status":{"privacyStatus":privacy,"selfDeclaredMadeForKids":False,"containsSyntheticMedia":True}}
    req=yt.videos().insert(part="snippet,status",body=body,media_body=MediaFileUpload(str(out/"film.mp4"),mimetype="video/mp4",resumable=True,chunksize=8*1024*1024))
    response=None
    while response is None:
        status,response=req.next_chunk()
        if status:print(f"Upload {status.progress():.0%}")
    result={"video_id":response["id"],"url":"https://www.youtube.com/watch?v="+response["id"],"privacy":privacy};save(receipt,result);print(result["url"])
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("action",choices=["plan","produce","render","publish"])
    ap.add_argument("--config",default="productions/trifles.json")
    ap.add_argument("--script",help="Local speaker-labelled original text")
    ap.add_argument("--output",default="output/trifles")
    ap.add_argument("--paid",action="store_true")
    ap.add_argument("--max-images",type=int,default=0)
    ap.add_argument("--max-chars",type=int,default=0)
    ap.add_argument("--quality",choices=["low","medium","high"],default="medium")
    ap.add_argument("--privacy",choices=["private","unlisted","public"],default="unlisted")
    args=ap.parse_args()
    cfg=read(Path(args.config));out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
    if args.action=="publish":upload(cfg,out,args.privacy);return
    txt=import_source(cfg,out,args.script);pl=plan(cfg,txt)
    pp=out/"plan.json"
    if pp.exists() and digest(read(pp))!=digest(pl):raise ValueError("Plan changed; use new output directory to protect cached media")
    save(pp,pl)
    print(f"{len(pl['rows'])} turns; {len(pl['shots'])} shots; {pl['characters']} spoken characters; {len(pl['shots'])+len(cfg['cast'])+1} image requests before retries.")
    if args.action=="plan":return
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):raise RuntimeError("Install FFmpeg and ffprobe")
    if args.action=="produce":
        if not args.paid:raise ValueError("Paid generation disabled. Review plan, then pass --paid and explicit caps")
        if not os.getenv("OPENAI_API_KEY") or not os.getenv("ELEVENLABS_API_KEY"):raise ValueError("Set both API keys locally in .env")
        if args.max_images<len(pl["shots"])+len(cfg["cast"])+1 or args.max_chars<pl["characters"]:raise ValueError("Caps do not cover the production estimate")
        visuals(cfg,pl,out,args);generate_audio(cfg,pl,out,args)
    render(cfg,pl,out,args)
if __name__=="__main__":main()
