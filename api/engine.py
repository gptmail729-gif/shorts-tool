"""Image-slide Short engine: guide URL -> 1080x1920 MP4. No presenter."""
import io, os, re, json, math, html, struct, subprocess, tempfile, time, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

W,H=1080,1920
UA={"User-Agent":"Mozilla/5.0 (compatible; ShoeMatchShorts/1.0)"}
def fetch(url,timeout=30):
    req=urllib.request.Request(url,headers=UA)
    with urllib.request.urlopen(req,timeout=timeout) as r: return r.read(),r.headers.get_content_type()
def clean(s): return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",s or ""))).strip()
def first_sentence(s,n=110):
    s=clean(s); m=re.split(r"(?<=[.!?])\s+",s); out=m[0] if m else s
    return out[:n].rstrip(" ,;") + ("…" if len(out)>n else "")

class GuideParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.h1=""; self.cur=None; self.buf=""; self.sections=[]; self.og=""
        self.in_h=None; self.in_p=False; self.pbuf=""
    def handle_starttag(self,t,a):
        d=dict(a)
        if t=="meta" and d.get("property")=="og:image": self.og=d.get("content","")
        if t in ("h1","h2","h3"): self.in_h=t; self.buf=""
        if t=="p" and self.cur is not None: self.in_p=True; self.pbuf=""
        if t=="img" and self.cur is not None and not self.cur.get("image"):
            src=d.get("src") or d.get("data-src") or ""
            if src and "logo" not in src.lower(): self.cur["image"]=src
    def handle_endtag(self,t):
        if t==self.in_h:
            txt=clean(self.buf)
            if t=="h1" and not self.h1: self.h1=txt
            if t=="h3" and txt:
                self.cur={"name":txt,"why":"","image":""}; self.sections.append(self.cur)
            if t=="h2": self.cur=None
            self.in_h=None
        if t=="p" and self.in_p:
            if self.cur is not None and not self.cur["why"]: self.cur["why"]=first_sentence(self.pbuf)
            self.in_p=False
    def handle_data(self,d):
        if self.in_h: self.buf+=d
        if self.in_p: self.pbuf+=d

def parse_guide(url):
    raw,_=fetch(url); p=GuideParser(); p.feed(raw.decode("utf-8","ignore"))
    secs=[]
    for s in p.sections:
        name=re.sub(r"^\d+[.)]\s*","",s["name"]).strip()
        low=name.lower()
        if any(k in low for k in ["faq","question","avoid","conclusion","final","how to","tips","styling"]):
            if "avoid" in low and s["why"]: secs.append({"name":"Colors to Avoid","why":s["why"],"image":s["image"] or p.og,"avoid":True})
            continue
        if len(name)>42: continue
        secs.append({"name":name,"why":s["why"] or f"{name} works beautifully with this outfit.",
                     "image":urllib.parse.urljoin(url,s["image"] or p.og)})
    # dedupe, cap 8 colors + avoid
    seen=set(); colors=[]
    for s in secs:
        if s.get("avoid"): continue
        if s["name"].lower() in seen: continue
        seen.add(s["name"].lower()); colors.append(s)
    avoid=[s for s in secs if s.get("avoid")]
    title=p.h1 or "Shoe Color Guide"
    return {"title":title,"url":url,"colors":colors[:8],"avoid":avoid[:1],"hero":p.og}

def guides_list():
    raw,_=fetch("https://shoematch.io/sitemap-posts.xml")
    urls=re.findall(r"<loc>(https://shoematch\.io/[^<]+)</loc>",raw.decode())
    out=[]
    for u in urls:
        slug=u.rstrip("/").split("/")[-1]
        if any(k in slug for k in ["shoes-go-with","shoes-to-wear","what-to-wear-with","shoe-colors","color-shoes"]):
            out.append({"url":u,"title":slug.replace("-"," ").title()})
    return out[:400]

# ---------- slides ----------
_FONT_DIR=os.path.join(os.path.dirname(os.path.abspath(__file__)),"fonts")
def font(sz,bold=True):
    # Bundled font first: Vercel has no system fonts, and PIL load_default()
    # silently renders tiny bitmap text. Fail loud instead of shipping that.
    name="DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    paths=[os.path.join(_FONT_DIR,name),
           "/usr/share/fonts/truetype/dejavu/"+name,
           "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
    for p in paths:
        if os.path.exists(p): return ImageFont.truetype(p,sz)
    raise RuntimeError("Bundled font missing: api/fonts/"+name+" — upload it with the deploy")
def wrap(d,text,f,maxw):
    words=text.split(); lines=[]; cur=""
    for w in words:
        t=(cur+" "+w).strip()
        if d.textlength(t,font=f)<=maxw: cur=t
        else: lines.append(cur); cur=w
    if cur: lines.append(cur)
    return lines
def load_img(url):
    try:
        raw,_=fetch(url,20); return Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:
        return Image.new("RGB",(1280,720),(164,19,60))
def _crop_aspect(img,asp):
    w,h=img.size
    if w/h>asp:
        cw=int(h*asp); x=(w-cw)//2; return img.crop((x,0,x+cw,h))
    ch=int(w/asp); y=max(0,(h-ch)//2); return img.crop((0,y,w,y+ch))
def _enhance(img,size):
    out=img.resize(size,Image.LANCZOS)
    out=ImageEnhance.Color(out).enhance(1.04)
    out=ImageEnhance.Contrast(out).enhance(1.03)
    return out.filter(ImageFilter.UnsharpMask(radius=2,percent=85,threshold=3))
CANVAS_H=1960  # slide rendered 40px taller than 1920: vertical-only pan crop, text never clipped
DY=20
def slide(img,title,big,why,idx,total,accent=(164,19,60),match=""):
    """Full-width outfit image (1080x1280 crop), big color name in top band,
    caption in bottom band. Text never over face/shoes. Canvas 1080x1960 for pan."""
    # blurred bg: downscale-blur-upscale (same look, far cheaper than full-res blur)
    bg=_crop_aspect(img,W/CANVAS_H).resize((270,490),Image.BILINEAR).filter(ImageFilter.GaussianBlur(14))
    bg=bg.resize((W,CANVAS_H),Image.BILINEAR)
    bg=ImageEnhance.Brightness(bg).enhance(0.42)
    fg=_enhance(_crop_aspect(img,1080/1280),(1080,1280))
    bg.paste(fg,(0,260+DY))
    d=ImageDraw.Draw(bg,"RGBA")
    # top band: brand + counter + big color name
    d.rounded_rectangle([36,30+DY,392,96+DY],33,fill=(255,255,255,238))
    d.text((64,44+DY),"Shoe Match",font=font(38),fill=accent)
    d.text((W-44,44+DY),f"{idx}/{total}",font=font(38),fill=(255,255,255),anchor="ra")
    name=big.upper(); sz=104
    while sz>56 and d.textlength(name,font=font(sz))>W-80: sz-=6
    lines=wrap(d,name,font(sz),W-80)[:2]
    y=(118 if len(lines)==1 else 104)+DY
    for line in lines:
        d.text((W//2,y),line,font=font(sz),fill=(255,255,255),anchor="ma",stroke_width=2,stroke_fill=(0,0,0,140)); y+=sz+8
    # bottom band below image: "Red Dress + Nude Shoes = Best Match" + why (shoes never covered)
    y=1572+DY
    if match:
        sz=58
        while sz>40 and d.textlength(match,font=font(sz))>W-70: sz-=4
        for line in wrap(d,match,font(sz),W-70)[:2]:
            d.text((W//2,y),line,font=font(sz),fill=(255,214,90),anchor="ma",stroke_width=2,stroke_fill=(0,0,0,160)); y+=sz+10
        y+=4
    for line in wrap(d,why,font(42,False),W-110)[:2]:
        d.text((W//2,y),line,font=font(42,False),fill=(255,255,255),anchor="ma",stroke_width=1,stroke_fill=(0,0,0,140)); y+=52
    for i in range(total):
        cx=W//2-(total-1)*26+i*52
        d.ellipse([cx-11,1792+DY,cx+11,1814+DY],fill=(255,255,255,255) if i<idx else (255,255,255,90))
    d.text((W//2,1832+DY),"shoematch.io",font=font(36),fill=(255,255,255),anchor="ma")
    return bg
def end_slide(title):
    bg=Image.new("RGB",(W,CANVAS_H),(164,19,60)); d=ImageDraw.Draw(bg,"RGBA")
    d.ellipse([-300,-300+DY,500,500+DY],fill=(255,255,255,28)); d.ellipse([650,1350+DY,1400,2100+DY],fill=(255,255,255,22))
    d.text((W//2,620+DY),"Full guide at",font=font(54,False),fill=(255,220,232),anchor="ma")
    d.text((W//2,710+DY),"shoematch.io",font=font(104),fill=(255,255,255),anchor="ma")
    y=920+DY
    for line in wrap(d,title,font(46),W-160)[:3]:
        d.text((W//2,y),line,font=font(46),fill=(255,240,245),anchor="ma"); y+=60
    d.text((W//2,1250+DY),"Which color would you pick?",font=font(52),fill=(255,255,255),anchor="ma")
    d.text((W//2,1350+DY),"Tell us in the comments",font=font(44,False),fill=(255,220,232),anchor="ma")
    return bg

def ffmpeg_bin():
    try:
        import imageio_ffmpeg; return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception: return "ffmpeg"
def duration(path):
    r=subprocess.run([ffmpeg_bin(),"-i",path],capture_output=True,text=True)
    m=re.search(r"Duration: (\d+):(\d+):([\d.]+)",r.stderr)
    return int(m.group(1))*3600+int(m.group(2))*60+float(m.group(3)) if m else 4.0
def tts(text,path):
    """edge-tts, fallback gTTS, fallback silence. Returns voice name."""
    try:
        import asyncio, edge_tts
        async def go():
            await asyncio.wait_for(edge_tts.Communicate(text,"en-US-AriaNeural",rate="+8%").save(path),timeout=40)
        asyncio.run(go())
        if os.path.getsize(path)>2000: return "edge-tts Aria"
    except Exception: pass
    try:
        from gtts import gTTS; gTTS(text,lang="en").save(path)
        if os.path.getsize(path)>2000: return "gTTS"
    except Exception: pass
    subprocess.run([ffmpeg_bin(),"-y","-f","lavfi","-i","anullsrc=r=44100:cl=stereo","-t","3",path],capture_output=True)
    return "silent (TTS unavailable)"

def write_yuv(im,path):
    """Slide -> raw yuv420p single frame. Looping raw frames in ffmpeg avoids
    re-decoding a PNG + lanczos scale on every frame (the old 300s timeout cause)."""
    r=subprocess.run([ffmpeg_bin(),"-y","-v","error","-f","rawvideo","-pix_fmt","rgb24",
                      "-s",f"{im.width}x{im.height}","-i","-","-pix_fmt","yuv420p","-f","rawvideo",path],
                     input=im.tobytes(),capture_output=True,timeout=60)
    if r.returncode: raise RuntimeError("yuv convert failed: "+r.stderr.decode()[-300:])

CAP_BYTES=3150000  # base64 JSON in Vercel ~4.5MB response: raw must stay ~<=3.15MB
def compress_to_cap(src,tmp,log=lambda s:None):
    """Adaptive re-encode until <=CAP. Bitrate-targeted 2-pass ladder; keeps 1080x1920 + all colors."""
    if os.path.getsize(src)<=CAP_BYTES: return src
    dur=max(1.0,duration(src))
    # (target_bytes, fps, audio_kbps, preset)
    ladder=[(3150000,25,96,"superfast"),(3000000,24,64,"superfast"),(2800000,20,64,"superfast"),(2500000,15,48,"superfast")]
    best=None
    for i,(target,fps,ak,preset) in enumerate(ladder):
        vk=max(120,int(target*8/dur/1000)-ak-8)  # kbps, small mux overhead margin
        out=os.path.join(tmp,f"small{i}.mp4"); logp=os.path.join(tmp,f"pass{i}")
        log(f"Compressing to fit hosting limit (try {i+1}, {vk}kbps video)")
        vf=f"fps={fps},format=yuv420p"
        common=[ffmpeg_bin(),"-y","-i",src,"-vf",vf,"-c:v","libx264","-preset",preset,
                "-b:v",f"{vk}k","-maxrate",f"{int(vk*1.15)}k","-bufsize",f"{vk*2}k",
                "-x264-params","aq-mode=3:psy-rd=0.8","-passlogfile",logp]
        r1=subprocess.run(common+["-pass","1","-an","-f","mp4",os.devnull],capture_output=True,text=True,timeout=280)
        if r1.returncode: continue
        r2=subprocess.run(common+["-pass","2","-c:a","aac","-b:a",f"{ak}k","-ar","44100","-ac","2",
                                  "-movflags","+faststart",out],capture_output=True,text=True,timeout=280)
        if r2.returncode or not os.path.exists(out): continue
        if best is None or os.path.getsize(out)<os.path.getsize(best): best=out
        if os.path.getsize(out)<=CAP_BYTES: return out
    return best or src

def upload_blob(data,pathname):
    """Upload MP4 to Vercel Blob (free tier) -> public URL. Needs BLOB_READ_WRITE_TOKEN env
    (auto-added when a Blob store is connected to the Vercel project)."""
    token=os.environ.get("BLOB_READ_WRITE_TOKEN","")
    if not token: return None
    url="https://blob.vercel-storage.com/?pathname="+urllib.parse.quote(pathname)
    req=urllib.request.Request(url,data=data,method="PUT",headers={
        "authorization":"Bearer "+token,"x-api-version":"10",
        "x-vercel-blob-access":"public","x-content-type":"video/mp4",
        "x-add-random-suffix":"1","x-cache-control-max-age":"2592000"})
    with urllib.request.urlopen(req,timeout=120) as r:
        return json.loads(r.read())["url"]

def outfit_name(title):
    t=title.strip().rstrip("?")
    m=re.search(r"(?:go with|wear with|pair with)\s+(?:a\s+|an\s+|the\s+)?(.+)$",t,re.I)
    if m: return m.group(1).strip().title()
    m=re.search(r"shoes for\s+(?:a\s+|an\s+|the\s+)?(.+)$",t,re.I)
    if m: return m.group(1).strip().title()
    return t[:34]
def render(guide,log=lambda s:None):
    colors=guide["colors"][:8]
    if not colors: raise ValueError("No color sections found in this guide")
    scenes=[]
    scenes.append({"img":guide.get("hero") or colors[0]["image"],"big":f"{len(colors)} Shoe Colors",
                   "why":guide["title"],"voice":f"{guide['title']}. Here are {len(colors)} shoe colors that work."})
    for i,c in enumerate(colors,1):
        scenes.append({"img":c["image"],"big":f"{i}. {c['name']}","why":c["why"],
                       "match":f"{outfit_name(guide['title'])} + {c['name']} = Best Match",
                       "voice":f"Number {i}, {c['name']}. {c['why']}"})
    for a in guide.get("avoid",[]):
        scenes.append({"img":a["image"],"big":"Colors to Avoid","why":a["why"],"voice":f"Colors to avoid. {a['why']}"})
    scenes.append({"end":True,"voice":"Full guide at Shoe Match dot I O. Which color would you pick? Tell us in the comments."})
    tmp=tempfile.mkdtemp(prefix="shorts-"); t0=time.time()
    def prep(i,sc):
        aud=os.path.join(tmp,f"a{i}.mp3"); voice=tts(sc["voice"],aud)
        dur=max(2.6,duration(aud)+0.45)
        if sc.get("end"): im=end_slide(guide["title"])
        else: im=slide(load_img(sc["img"]),guide["title"],sc["big"],sc["why"],i+1,len(scenes),match=sc.get("match",""))
        yuv=os.path.join(tmp,f"s{i}.yuv"); write_yuv(im,yuv)
        return {"aud":aud,"dur":dur,"yuv":yuv,"voice":voice}
    # TTS + image fetch + slide render in parallel (network-bound, was sequential)
    with ThreadPoolExecutor(max_workers=5) as ex:
        prepped=list(ex.map(lambda p:prep(*p),enumerate(scenes)))
    voice_used=prepped[-1]["voice"] if prepped else ""
    print(f"[shorts] prep {len(scenes)} scenes in {time.time()-t0:.1f}s voice={voice_used}",flush=True)
    def encode(i,p):
        dur=p["dur"]; clip=os.path.join(tmp,f"c{i}.mp4")
        # vertical-only slow pan (crop, no per-frame scale) + fade; raw yuv loop input
        vf=(f"crop={W}:{H}:x=0:y='2*round((4+32*t/{dur:.2f})/2)',"
            f"fade=t=in:st=0:d=0.3,fade=t=out:st={dur-0.3:.2f}:d=0.3")
        r=subprocess.run([ffmpeg_bin(),"-y","-v","error","-stream_loop","-1","-f","rawvideo",
            "-pix_fmt","yuv420p","-s",f"{W}x{CANVAS_H}","-r","25","-i",p["yuv"],"-i",p["aud"],"-vf",vf,
            "-af","apad,atrim=0:"+f"{dur:.2f}","-t",f"{dur:.2f}","-c:v","libx264","-preset","veryfast","-crf","16",
            "-threads","2","-profile:v","high","-level","4.1",
            "-c:a","aac","-b:a","128k","-ar","44100","-ac","2",clip],capture_output=True,text=True,timeout=240)
        if r.returncode: raise RuntimeError("ffmpeg scene failed: "+r.stderr[-400:])
        return clip
    with ThreadPoolExecutor(max_workers=3) as ex:
        clips=list(ex.map(lambda p:encode(*p),enumerate(prepped)))
    print(f"[shorts] encode done, total {time.time()-t0:.1f}s",flush=True)
    lst=os.path.join(tmp,"list.txt"); open(lst,"w").write("\n".join(f"file '{c}'" for c in clips))
    out=os.path.join(tmp,"short.mp4")
    r=subprocess.run([ffmpeg_bin(),"-y","-f","concat","-safe","0","-i",lst,"-c","copy","-movflags","+faststart",out],
                     capture_output=True,text=True,timeout=120)
    if r.returncode: raise RuntimeError("concat failed: "+r.stderr[-400:])
    data=open(out,"rb").read()
    names=", ".join(c["name"] for c in colors)
    meta={"title":f"{guide['title']} | {len(colors)} Best Shoe Colors #shorts",
          "description":f"{guide['title']}\nBest shoe colors: {names}.\nFull guide: {guide['url']}\n#shorts #shoematch #outfitideas #shoecolors",
          "tags":["shoe colors","outfit ideas","what color shoes","shoematch","fashion tips","shorts"],
          "duration":round(duration(out),1),"bytes":len(data),"voice":voice_used,"scenes":len(scenes)}
    return data,meta
