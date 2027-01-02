"""The colour code behind the home page (docs/specs/home-new-look-F.md §6.1): a cover's
five chart colours, the colourless set, the sixth "other" colour, the dark hero palette,
accent text and the cover-border test.

**Pure: an image in, values out.** No database, no network, and it imports nothing
project-level. Ported from the design handoff's colour functions; the bodies are kept as
they were so their output matches the signed-off boards (checked against the handoff's
175 vectors when this was written: the covers are not ours to publish, so the suite uses
generated images). Edits: `load` takes an image instead of a path, the sixth-colour
helpers are prefixed `_six_`, and `edge_flags`, `accent_text` and `analyse` are Symr's.
`palette_v` is deterministic (k-means seed 0) and takes about 0.15 s a mode.
"""

import itertools
import math

import numpy as np
from PIL import Image

# -- colour maths --------------------------------------------------------------
def srgb_to_lin(c): c=np.asarray(c,float); return np.where(c<=0.04045,c/12.92,((c+0.055)/1.055)**2.4)
def lin_to_srgb(c): c=np.asarray(c,float); return np.where(c<=0.0031308,12.92*c,1.055*np.clip(c,0,None)**(1/2.4)-0.055)
M1=np.array([[0.4122214708,0.5363325363,0.0514459929],[0.2119034982,0.6806995451,0.1073969566],[0.0883024619,0.2817188376,0.6299787005]])
M2=np.array([[0.2104542553,0.7936177850,-0.0040720468],[1.9779984951,-2.4285922050,0.4505937099],[0.0259040371,0.7827717662,-0.8086757660]])
def lin_to_oklab(l): lms=np.cbrt(l@M1.T); return lms@M2.T
def oklab_to_lin(o):
    lms=o@np.linalg.inv(M2).T; return (lms**3)@np.linalg.inv(M1).T
def lch_to_lin(L,C,h):
    a=C*math.cos(math.radians(h)); b=C*math.sin(math.radians(h)); return oklab_to_lin(np.array([L,a,b]))
def in_gamut(l,eps=1e-4): return bool(np.all(l>=-eps) and np.all(l<=1+eps))
def hexc(l):
    s=np.clip(lin_to_srgb(np.clip(l,0,1)),0,1); return '#%02X%02X%02X'%tuple(int(round(x*255)) for x in s)
def hex_lin(h): h=h.lstrip('#'); return srgb_to_lin([int(h[i:i+2],16)/255 for i in (0,2,4)])
def lum(l): return 0.2126*l[0]+0.7152*l[1]+0.0722*l[2]
def contrast(l1,l2): a,b=sorted([lum(l1),lum(l2)]); return (b+0.05)/(a+0.05)
M6=np.array([[0.547494,0.607765,-0.155259],[0.181692,0.781742,0.036566],[-0.010410,0.027275,0.983136]])
CARD={'light':hex_lin('#FCFAF7'),'dark':hex_lin('#282725')}
BRAND={'light':['#007D58','#1A74E8','#9F9300','#A3238A','#BE2F0A'],'dark':['#22A97A','#3B8DE0','#F5C518','#BD47AE','#E8552A']}
CHROMA_MIN=0.035   # below this a pixel counts as grey
def kmeans(X,w,k,iters=25,seed=0):
    rng=np.random.default_rng(seed); n=len(X)
    c=[X[rng.choice(n,p=w/w.sum())]]
    for _ in range(1,k):
        d=np.min([((X-ci)**2).sum(1) for ci in c],axis=0)*w
        if d.sum()==0: break
        c.append(X[rng.choice(n,p=d/d.sum())])
    c=np.array(c)
    for _ in range(iters):
        lab=np.argmin(((X[:,None,:]-c[None])**2).sum(2),1)
        for j in range(len(c)):
            m=lab==j
            if m.any(): c[j]=(X[m]*w[m,None]).sum(0)/w[m].sum()
    return c,lab
def hue_gap(a,b): d=abs(a-b)%360; return min(d,360-d)
def load(image, size=72):
    im = image.convert('RGB').resize((size, size), Image.LANCZOS)
    return np.asarray(im, float).reshape(-1, 3) / 255

# -- the five chart colours ----------------------------------------------------
WL=1.6           # lightness weight in the distance (value is easier to see than hue for the owner)
T_OK=22 
T_RELAX=18          # weighted distance every pair should keep before other hues are brought in
C_VIVID=0.12     # a chromatic candidate needs at least this much chroma to count as vivid
C_SOFT=0.05      # softened version of a cover hue
L_STEP=0.02
NEUTRAL_H=70; NEUTRAL_C=0.008
LMIN={'light':0.24,'dark':None}; LMAX={'light':None,'dark':0.96}
def lab_sim(l):
    l=np.clip(M6@np.clip(l,0,1),0,1)
    X=0.4124*l[0]+0.3576*l[1]+0.1805*l[2]; Y=0.2126*l[0]+0.7152*l[1]+0.0722*l[2]; Z=0.0193*l[0]+0.1192*l[1]+0.9505*l[2]
    f=lambda t: t**(1/3) if t>0.008856 else 7.787*t+16/116
    fx,fy,fz=f(X/0.95047),f(Y),f(Z/1.08883); return np.array([WL*(116*fy-16),500*(fx-fy),200*(fy-fz)])
def cmax(L,h):
    lo,hi=0.0,0.40
    for _ in range(18):
        m=(lo+hi)/2
        if in_gamut(lch_to_lin(L,m,h)): lo=m
        else: hi=m
    return lo
def cands_for(L0s,h,C,mode,kind,meta):
    out=[]
    for L in L0s:
        c=min(C if C is not None else 0.95*cmax(L,h),0.32)
        if C is None and c<C_VIVID: continue
        l=np.clip(lch_to_lin(L,c,h),0,1)
        if contrast(l,CARD[mode])<3.0: continue
        out.append(dict(L=L,C=c,h=h,lin=l,lab=lab_sim(l),kind=kind,**meta))
    return out
def Lrange(mode):
    lo=LMIN['light'] if mode=='light' else 0.40
    hi=0.80 if mode=='light' else LMAX['dark']
    return np.round(np.arange(lo,hi+1e-9,L_STEP),3)
def cover_hues(image,maxh=8):
    px=load(image); lab=lin_to_oklab(srgb_to_lin(px))
    L=lab[:,0]; C=np.hypot(lab[:,1],lab[:,2])
    chrom=(C>=CHROMA_MIN)&(L>0.12)&(L<0.98)
    cl=[]
    if chrom.sum()>=20:
        X=np.c_[L[chrom]*0.5,lab[chrom,1]*2,lab[chrom,2]*2]
        k=min(12,max(2,int(chrom.sum()//30)))
        cent,lbl=kmeans(X,np.ones(chrom.sum()),k)
        for j in range(len(cent)):
            m=lbl==j
            if m.sum()<4: continue
            a=float(lab[chrom,1][m].mean()); b=float(lab[chrom,2][m].mean())
            Cj=max(math.hypot(a,b),float(np.percentile(C[chrom][m],80)))
            pop=m.sum()/len(px)
            cl.append(dict(h=math.degrees(math.atan2(b,a))%360,C=Cj,L=float(L[chrom][m].mean()),pop=pop,score=pop**0.5*Cj**1.2))
    cl.sort(key=lambda d:-d['score'])
    hues=[]
    for c in cl:
        if all(hue_gap(c['h'],x['h'])>=15 for x in hues): hues.append(c)
        if len(hues)>=maxh: break
    return hues,cl
def brownish(c):
    """dark oranges and yellows read as brown or olive"""
    if c['kind']=='soft': return 35<=c['h']<=125
    if c['kind'] not in ('cover','other'): return False
    return (35<=c['h']<65 and c['L']<0.50) or (65<=c['h']<=125 and c['L']<0.66)
def pick(pool,first,n,t=None):
    chosen=list(first) if isinstance(first,list) else [first]
    while len(chosen)<n and pool:
        best=None;bs=-1e9;bd=0
        ngrey=sum(1 for x in chosen if x['kind']=='grey')
        for c in pool:
            if c['kind']=='grey' and ngrey>=2: continue
            if brownish(c): continue
            d=min(float(np.linalg.norm(c['lab']-x['lab'])) for x in chosen)
            s=d+c['bonus']-(7 if brownish(c) else 0)
            if s>bs: bs=s;best=c;bd=d
        if best is None or bd<(t or T_OK): return chosen,False
        chosen.append(best)
    return chosen,len(chosen)>=n
def palette_v(image,n=5,mode='light'):
    hues,cl=cover_hues(image)
    Ls=Lrange(mode)
    pool=[]
    for r,hc in enumerate(hues):
        meta=dict(rank=r,nativeL=hc['L'])
        for c in cands_for(Ls,hc['h'],None,mode,'cover',meta):
            near=max(0,1-abs(c['L']-hc['L'])/0.15)      # prefer the cover's own lightness a little
            c['bonus']=3*near+max(0,2.5-0.6*r)+25*(c['C']-C_VIVID); pool.append(c)
        for c in cands_for(Ls,hc['h'],C_SOFT,mode,'soft',meta): c['bonus']=-8; pool.append(c)
    gl=np.round(np.arange(0.20 if mode=='light' else 0.40,(0.80 if mode=='light' else 0.97)+1e-9,L_STEP),3)
    for c in cands_for(gl,NEUTRAL_H,NEUTRAL_C,mode,'grey',dict(rank=99,nativeL=None)): c['bonus']=-8; pool.append(c)
    if not hues:
        # no colour at all: two emeralds and three greys, never the brand chart set
        r=green_greys(mode); r['hues']=[]; return r
    # first: the strongest cover colour, at its own lightness if that is valid, else the nearest valid one
    top=[c for c in pool if c['kind']=='cover' and c['rank']<=2]
    first=max(top,key=lambda c:3*max(0,1-abs(c['L']-c['nativeL'])/0.15)+max(0,2.5-0.6*c['rank'])+50*(c['C']-C_VIVID)-(7 if brownish(c) else 0)) if top else None
    if first is not None and brownish(first):
        # a yellow or lime that can only be olive here: lean it to the nearest hue that can be bright
        hh=135 if first['h']>=95 else 50
        alt=cands_for(Ls,hh,None,mode,'cover',dict(rank=0,nativeL=first['nativeL']))
        alt=[c for c in alt if not brownish(dict(c,kind='cover'))]
        if alt:
            first=max(alt,key=lambda c:c['C']-abs(c['L']-c['nativeL'])*0.3); first['bonus']=0
    if first is None:
        first=max(pool,key=lambda c:c['C'])
    rest=[c for c in pool if c is not first]
    chosen,ok=pick(rest,first,n)
    tier='cover'
    if not ok:
        # first, accept a little less separation before leaving the cover's own colours
        chosen_r,ok_r=pick(rest,first,n,t=T_RELAX)
        if ok_r: chosen=chosen_r
        # then neighbouring hues only: 25 to 45 degrees either side of a cover hue
        extra=[]
        if not ok_r:
          seen=set()
          for xi,x in enumerate(hues[:4]):
            for d in (-45,-35,-25,25,35,45):
                hh=round((x['h']+d)%360)
                if hh in seen or min(hue_gap(hh,y['h']) for y in hues)<20: continue
                seen.add(hh)
                near=4*max(0,1-(abs(d)-25)/20)+max(0,2-0.5*xi)
                for c in cands_for(Ls,hh,None,mode,'other',dict(rank=50,nativeL=None)): c['bonus']=-2+near+25*(c['C']-C_VIVID); extra.append(c)
        if ok_r: tier='cover'
        else:
          rest2=[c for c in rest+extra if c not in chosen]
          chosen2,ok2=pick(rest2,chosen,n)
          chosen=chosen2; tier='other'
        if len(chosen)<n:   # last resort: best effort without the threshold
            rest2=[c for c in rest+extra if c not in chosen]
            pool3=[c for c in rest2 if c not in chosen]
            while len(chosen)<n and pool3:
                pool3=[c for c in pool3 if not (c['kind']=='grey' and sum(1 for x in chosen if x['kind']=='grey')>=2)] or pool3
                b=max(pool3,key=lambda c:min(float(np.linalg.norm(c['lab']-x['lab'])) for x in chosen)+c['bonus'])
                chosen.append(b); pool3.remove(b)
            tier='forced'
    mind=min(float(np.linalg.norm(a['lab']-b['lab'])) for i,a in enumerate(chosen) for b in chosen[i+1:])
    return dict(cols=[hexc(c['lin']) for c in chosen],kind=[c['kind'] for c in chosen],tier=tier,mind=round(mind,1),
                hues=[round(h['h']) for h in hues])

# -- covers with no colour at all ----------------------------------------------
def grey_cands(mode):
    out=[]
    for L in np.round(np.arange(0.16,0.985,0.01),3):
        l=np.clip(lch_to_lin(L,NEUTRAL_C,NEUTRAL_H),0,1)
        if contrast(l,CARD[mode])>=3.0: out.append(dict(L=float(L),lin=l,lab=lab_sim(l)))
    return out
def green_greys(mode):
    """Truly colourless covers (owner's call, Dec 15): brand emerald, a second emerald shade, and three greys."""
    em=hex_lin(BRAND[mode][0]); lab=lin_to_oklab(np.array([em]))[0]; H=math.degrees(math.atan2(lab[2],lab[1]))%360
    E=dict(L=float(lab[0]),lin=em,lab=lab_sim(em))
    Ls=np.round(np.arange(0.16,0.985,0.02),3)
    gs=[c for c in cands_for(Ls,H,None,mode,'cover',{}) if abs(c['L']-E['L'])>0.06]
    g=grey_cands(mode)[::2]
    best=None
    for s2 in gs:
        for combo in itertools.combinations(g,3):
            pts=[E['lab'],s2['lab']]+[c['lab'] for c in combo]
            d=min(float(np.linalg.norm(a-b)) for i,a in enumerate(pts) for b in pts[i+1:])
            if best is None or d>best[0]: best=(d,s2,combo)
    d,s2,combo=best
    combo=sorted(combo,key=lambda c:c['L'],reverse=(mode=='dark'))
    return dict(cols=[BRAND[mode][0],hexc(s2['lin'])]+[hexc(c['lin']) for c in combo],kind=['brand','brand','grey','grey','grey'],tier='greys',mind=round(d,1))

# -- the sixth, "other" colour -------------------------------------------------
def _six_hx(c): c=c.lstrip('#'); return [int(c[i:i+2],16)/255 for i in (0,2,4)]
def _six_lin(v): return v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4
def _six_lum(c): r,g,b=map(_six_lin,_six_hx(c)); return 0.2126*r+0.7152*g+0.0722*b
def _six_wcag(a,b): la,lb=sorted((_six_lum(a),_six_lum(b)),reverse=True); return (la+0.05)/(lb+0.05)
def _six_oklab(c):
    r,g,b=map(_six_lin,_six_hx(c))
    l=0.4122214708*r+0.5363325363*g+0.0514459929*b; m=0.2119034982*r+0.6806995451*g+0.1073969566*b; s=0.0883024619*r+0.2817188376*g+0.6299787005*b
    l,m,s=(x**(1/3) for x in (l,m,s))
    return (0.2104542553*l+0.7936177850*m-0.0040720468*s, 1.9779984951*l-2.4285922050*m+0.4505937099*s, 0.0259040371*l+0.7827717662*m-0.8086757660*s)
def _six_de(a,b): A,B=_six_oklab(a),_six_oklab(b); return math.dist(A,B)
def _six_grey_limit(bg,need=3.0,light_bg=True):
    rng=range(255,-1,-1) if light_bg else range(0,256)
    for v in rng:
        c='#%02X%02X%02X'%(v,v,v)
        if _six_wcag(c,bg)>=need: return c
_six_light=lambda bg:[_six_grey_limit(bg,3.0,True),'#000000','#007D58','#015A40','#22A97A','#2F5D8C']
_six_dark=lambda bg:[_six_grey_limit(bg,3.0,False),'#FFFFFF','#22A97A','#5FD3A6','#007D58','#6E9BD6']
def _six_dab(a,b): A,B=_six_oklab(a),_six_oklab(b); return math.hypot(A[1]-B[1],A[2]-B[2])
def _six_distinct(c,s,min_de=0.12):
    # OKLab overstates gaps between very dark colours (black vs a near-black reads as the same line),
    # so when two colours share a hue/neutrality, also require a real luminance contrast
    if _six_de(c,s)<min_de: return False
    if _six_dab(c,s)<0.06 and _six_wcag(c,s)<1.5: return False
    return True
def sixth_colour(series,bg,light=True,min_de=0.12,min_bg=3.0):
    cands=(_six_light if light else _six_dark)(bg); best=None
    for c in cands:
        score=min(min(_six_de(c,s) for s in series), (_six_wcag(c,bg)-1)/10)
        ok=all(_six_distinct(c,s,min_de) for s in series) and _six_wcag(c,bg)>=min_bg
        if ok: return c,cands
        if best is None or score>best[0]: best=(score,c)
    return best[1],cands

# -- the dark palette ------------------------------------------------------------
def dark_pal(hexes,min_ct=3.0,gap=22):
    out=[]
    for h in hexes:
        o=lin_to_oklab(hex_lin(h)); L,a,b=[float(x) for x in o]; C=(a*a+b*b)**0.5; hh=(np.degrees(np.arctan2(b,a)))%360
        L=max(L,0.40)
        while True:
            c=min(max(C,0.10),0.95*cmax(L,hh)); l=np.clip(lch_to_lin(L,c,hh),0,1)
            if contrast(l,CARD['dark'])>=min_ct or L>=0.92: break
            L+=0.02
        out.append([L,c,hh])
    # keep every pair apart (deuteranomaly view, lightness weighted) by lifting the later one
    for i in range(len(out)):
        for _ in range(30):
            li=np.clip(lch_to_lin(*out[i][:2],out[i][2]),0,1)
            d=min([float(np.linalg.norm(lab_sim(li)-lab_sim(np.clip(lch_to_lin(*out[j][:2],out[j][2]),0,1)))) for j in range(i)] or [99])
            if d>=gap or out[i][0]>=0.92: break
            out[i][0]+=0.03; out[i][1]=min(out[i][1],0.95*cmax(out[i][0],out[i][2]))
    return [hexc(np.clip(lch_to_lin(L,c,h),0,1)) for L,c,h in out]
def lift(h,min_ct=3.0):
    """any other colour that is too dark on the dark card: same hue, raised to 3:1"""
    return dark_pal([h],min_ct)[0] if contrast(hex_lin(h),CARD['dark'])<min_ct else h

# -- Symr's additions -----------------------------------------------------------

#: The cards of the two themes (theme D), for the border test and accent text.
THEME_CARD = {'light': '#FCFAF7', 'dark': '#181716'}
#: A border is drawn when more than this share of the cover's outer ring has less than
#: EDGE_CONTRAST against the card (handoff colour-system.md §12).
EDGE_SHARE = {'light': 0.15, 'dark': 0.20}
EDGE_CONTRAST = 1.12


def edge_flags(image):
    """{'light': bool, 'dark': bool}: whether this cover's edge blends into that
    theme's card, so it needs a border."""
    im = image.convert('RGB').resize((32, 32))
    ring = [srgb_to_lin([x / 255 for x in im.getpixel((i, j))])
            for i in range(32) for j in range(32) if i < 2 or j < 2 or i > 29 or j > 29]
    flags = {}
    for mode, card in THEME_CARD.items():
        bg = hex_lin(card)
        near = sum(1 for p in ring if contrast(p, bg) < EDGE_CONTRAST) / len(ring)
        flags[mode] = near > EDGE_SHARE[mode]
    return flags


#: The ridgelines behind the spotlights: the page they are on, how much of the colour goes
#: over it, and the OKLab lightness every one of them is drawn at.
RIDGE = {'light': ('#F7F4EF', 0.40, 0.82), 'dark': ('#262523', 0.20, 0.33)}


def ridge_line(colour, mode):
    """`colour` as that theme's ridgelines: always the same lightness, so no cover makes them
    strong behind the text or too pale to see. Worked out here and not in CSS, where a browser
    without `oklch(from ...)` draws no lines at all."""
    page, share, lightness = RIDGE[mode]
    over, under = (np.array([int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]) for c in (colour, page))
    _, a, b = lin_to_oklab(srgb_to_lin(over * share + under * (1 - share)))
    return hexc(oklab_to_lin(np.array([lightness, a, b])))


def accent_text(colour, mode):
    """`colour` as text on that theme's card at 4.5:1 or better: scaled darker in light
    (the boards' helper), raised in lightness at the same hue in dark."""
    bg = hex_lin(THEME_CARD[mode])
    if mode == 'light':
        rgb = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
        factor = 1.0
        while factor > 0:
            out = '#%02X%02X%02X' % tuple(int(round(c * factor)) for c in rgb)
            if contrast(hex_lin(out), bg) >= 4.5:
                return out
            factor -= 0.02
        return '#000000'
    L, a, b = [float(x) for x in lin_to_oklab(hex_lin(colour))]
    chroma = math.hypot(a, b)
    hue = math.degrees(math.atan2(b, a)) % 360
    out = colour
    while L <= 1.0:
        out = hexc(np.clip(lch_to_lin(L, min(chroma, cmax(L, hue)), hue), 0, 1))
        if contrast(hex_lin(out), bg) >= 4.5:
            return out
        L += 0.01
    return '#FFFFFF'
