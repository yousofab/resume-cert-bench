"""Render the canonical Markdown paper with optional ReportLab (not needed for experiments)."""
import argparse
from functools import partial
from html import escape
from pathlib import Path
import re
import textwrap

from reportlab.graphics.shapes import Drawing, Line, Rect, String, Polygon, Circle
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether,
)
from verify_publication import PUB, MANUSCRIPT, load, refreshed_text

FONT = Path("/usr/share/fonts/truetype/dejavu")
for name, filename in [
    ("Paper", "DejaVuSerif.ttf"), ("PaperBold", "DejaVuSerif-Bold.ttf"),
    ("Sans", "DejaVuSans.ttf"), ("SansBold", "DejaVuSans-Bold.ttf"),
]:
    pdfmetrics.registerFont(TTFont(name, str(FONT / filename)))
pdfmetrics.registerFontFamily("Paper", normal="Paper", bold="PaperBold")
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="SansBold")

NAVY = colors.HexColor("#142940")
INK = colors.HexColor("#1c2633")
MUTED = colors.HexColor("#4a5b6b")
TEAL = colors.HexColor("#006d70")
BLUE = colors.HexColor("#275c99")
GOLD = colors.HexColor("#9a5a08")
GRID = colors.HexColor("#dce4eb")
LIGHT = colors.HexColor("#edf3f6")
PAPER_WIDTH = A4[0] - 100
W = PAPER_WIDTH

styles = {
    "title": ParagraphStyle("title", fontName="SansBold", fontSize=20, leading=24,
                            textColor=NAVY, spaceAfter=12, keepWithNext=True),
    "author": ParagraphStyle("author", fontName="SansBold", fontSize=11, leading=14,
                            textColor=INK, spaceAfter=5, keepWithNext=True),
    "status": ParagraphStyle("status", fontName="Sans", fontSize=9, leading=13,
                            textColor=MUTED, spaceAfter=13, keepWithNext=True),
    "h2": ParagraphStyle("h2", fontName="SansBold", fontSize=14, leading=18,
                         textColor=NAVY, spaceBefore=11, spaceAfter=6, keepWithNext=True),
    "h3": ParagraphStyle("h3", fontName="SansBold", fontSize=11, leading=14,
                         textColor=TEAL, spaceBefore=9, spaceAfter=4, keepWithNext=True),
    "body": ParagraphStyle("body", fontName="Paper", fontSize=10.4, leading=14.9,
                           textColor=INK, spaceAfter=7, allowWidows=0, allowOrphans=0),
    "caption": ParagraphStyle("caption", fontName="Sans", fontSize=8.6, leading=12,
                              textColor=MUTED, spaceBefore=5, spaceAfter=8),
    "cell": ParagraphStyle("cell", fontName="Sans", fontSize=8.6, leading=11.2,
                           textColor=INK, alignment=TA_LEFT),
    "headcell": ParagraphStyle("headcell", fontName="SansBold", fontSize=8.2, leading=10.9,
                               textColor=colors.white),
    "ref": ParagraphStyle("ref", fontName="Paper", fontSize=9.1, leading=13,
                          textColor=INK, spaceAfter=5, leftIndent=17, firstLineIndent=-17,
                          allowWidows=0, allowOrphans=0),
}


def label(x, y, s, size=9, color=INK, anchor="start", bold=False):
    return String(x, y, str(s), fontName="SansBold" if bold else "Sans",
                  fontSize=size, fillColor=color, textAnchor=anchor)


def arrow(d, x1, y1, x2, y2, color=MUTED):
    import math
    d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=1.2))
    t = math.atan2(y2-y1, x2-x1)
    pts = [x2, y2, x2-7*math.cos(t-.45), y2-7*math.sin(t-.45),
           x2-7*math.cos(t+.45), y2-7*math.sin(t+.45)]
    d.add(Polygon(pts, strokeColor=color, fillColor=color))


def node(d,x,y,w,h,title,sub,fill=LIGHT):
    d.add(Rect(x,y,w,h,rx=4,ry=4,strokeColor=GRID,fillColor=fill))
    d.add(label(x+w/2,y+h-15,title,9,NAVY,"middle",True))
    for i,line in enumerate(textwrap.wrap(sub,24)):
        d.add(label(x+w/2,y+h-28-i*10,line,7.5,MUTED,"middle"))


def architecture():
    d=Drawing(W,176)
    # Private simulator and policy are distinct objects; verifier receives separate audit.
    node(d,26,114,148,55,"Simulator","private world; public contract & budget")
    node(d,W-174,114,148,55,"Policy","paid reads; proposed decision & evidence")
    node(d,W/2-89,12,178,54,"Verifier","scope, read ledger, budget & compatible-world check",colors.HexColor("#e6f4f2"))
    arrow(d,175,149,W-176,149)
    d.add(label(W/2,155,"public read port",7.5,MUTED,"middle"))
    arrow(d,100,113,W/2-55,67)
    d.add(label(97,87,"trusted audit",7.5,MUTED,"start"))
    arrow(d,W-100,113,W/2+55,67)
    d.add(label(W-99,87,"certificate",7.5,MUTED,"end"))
    d.add(label(W/2,1,"Allow / block / defer; reject invalid transcript",8,NAVY,"middle",True))
    return d, "Figure 1. Evidence and trust boundaries. The checker uses the private snapshot only for provenance, not to infer the answer from unread fields."


def coverage():
    d=Drawing(W,205)
    data=load("confirmatory_v1")["budget_grid"]
    x0,y0=49,48
    xstep=(W-77)/4
    h=135
    for v in (0,24,48,72,96):
        yy=y0+h*v/96
        d.add(Line(x0,yy,W-28,yy,strokeColor=GRID,strokeWidth=.7))
        d.add(label(x0-8,yy-3,v,8,MUTED,"end"))
    for b in range(5):
        d.add(label(x0+b*xstep,y0-14,b,8,MUTED,"middle"))
    d.add(label(x0,y0+h+9,"Certified snapshots (of 96)",8.5,NAVY))
    d.add(label(W/2,19,"Hard read budget (units)",8.5,NAVY,"middle"))
    for key,name,col,dash,offset in [
        ("fixed","Fixed",BLUE,None,0),
        ("adaptive","Greedy",TEAL,[4,2],0),
        ("optimal_tree","Exact tree",GOLD,[2,2],0),
        ("random","Random",MUTED,[1,3],0),
    ]:
        vals=[data[str(b)][key]["certified_allow"]+data[str(b)][key]["certified_block"] for b in range(5)]
        points=[(x0+i*xstep,y0+h*v/96) for i,v in enumerate(vals)]
        for (xa,ya),(xb,yb) in zip(points,points[1:]):
            d.add(Line(xa,ya,xb,yb,strokeColor=col,strokeWidth=1.7,strokeDashArray=dash))
        for x,y in points:
            d.add(Circle(x,y,2,strokeColor=col,fillColor=colors.white,strokeWidth=1))
    for i,(name,col,dash) in enumerate([("Fixed",BLUE,None),("Greedy",TEAL,[4,2]),("Exact tree",GOLD,[2,2]),("Random",MUTED,[1,3])]):
        x=55+i*111
        d.add(Line(x,5,x+18,5,strokeColor=col,strokeWidth=1.7,strokeDashArray=dash))
        d.add(label(x+23,2,name,8,MUTED))
    return d, "Figure 2. Confirmatory coverage, N=96 at each budget. Overlapping lines represent ties (notably fixed and greedy at two reads). Each method's actual cost is in Table 2."


def availability():
    d=Drawing(W,150)
    data=load("research_closeout_v1")["budget_two"]
    x0=78
    w=W-x0-16
    cats=(
        ("Certified",TEAL,"certified"),
        ("Affordable but deferred",GOLD,"affordable_deferred"),
        ("No affordable proof",colors.HexColor("#cfd8e2"),"over_budget_deferred"),
    )
    for i,(title,k) in enumerate([("Singleton","primary_regime_grid"),("Grouped","grouped"),("Repriced","unequal")]):
        y=105-i*31
        row=data[k]["policies"]["adaptive"]
        d.add(label(x0-8,y+7,title,8.5,NAVY,"end",True))
        x=x0
        for _,col,field in cats:
            v=row[field]
            bw=w*v/96
            d.add(Rect(x,y,bw,19,fillColor=col,strokeColor=colors.white,strokeWidth=.6))
            d.add(label(x+bw/2,y+5.5,v,8.2,INK if field=="over_budget_deferred" else colors.white,"middle",True))
            x+=bw
    for colnum,(name,col,_) in enumerate(cats):
        x=[8,119,302][colnum]
        d.add(Rect(x,10,10,10,fillColor=col,strokeColor=None))
        d.add(label(x+15,10.5,name,7.8,MUTED))
    d.add(label(x0,135,"Same 96 snapshots; budget = 2 units",8.5,NAVY))
    return d, "Figure 3. Evidence availability for fixed and greedy (identical categories in each regime). Affordable-but-deferred counts require hindsight and need not be jointly reachable by a single policy."


FIGURES={"architecture":architecture, "coverage":coverage, "availability":availability}


def inline(text):
    # Escape XML before applying the small supported markup subset. URLs are explicit.
    text=escape(text)
    text=re.sub(r"\*\*(.+?)\*\*",r"<b>\1</b>",text)
    text=re.sub(r"https://[^\s<>]+",lambda m: f'<link href="{m[0]}" color="#275c99">{m[0]}</link>',text)
    return text


def para(text, style="body"):
    return Paragraph(inline(text),styles[style])


def table_flow(lines, caption, idx):
    rows=[[s.strip() for s in line.strip("|").split("|")] for line in lines]
    contents=[[para(cell,"headcell" if i==0 else "cell") for cell in row]
              for i,row in enumerate([rows[0],*rows[2:]])]
    fractions = {
        1:[.16,.07,.095,.13,.13,.13,.14,.145],
        2:[.16,.21,.21,.22,.20],
        3:[.19,.20,.20,.21,.20],
        4:[.21,.43,.36],
    }[idx]
    denom=sum(fractions)
    t=Table(contents,colWidths=[W*f/denom for f in fractions],repeatRows=1,hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),NAVY),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,LIGHT]),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),6),("RIGHTPADDING",(0,0),(-1,-1),6),
        ("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6),
        ("LINEBELOW",(0,-1),(-1,-1),.7,GRID)
    ]))
    return KeepTogether([para(caption,"caption"),t,Spacer(1,8)])


def page(c,doc):
    width,height=A4
    c.saveState()
    c.setStrokeColor(GRID)
    c.line(50,height-36,width-50,height-36)
    c.setFont("SansBold",8)
    c.setFillColor(NAVY)
    c.drawString(50,height-29,"RESUMECERT  /  RESEARCH MANUSCRIPT")
    c.setFont("Sans",8)
    c.setFillColor(MUTED)
    c.drawRightString(width-50,height-29,"Version 1.0   ·   December 2026")
    c.line(50,36,width-50,36)
    c.drawString(50,23,"Author review copy  •  Not peer reviewed")
    c.drawRightString(width-50,23,str(doc.page))
    c.restoreState()


def render(path):
    if refreshed_text()!=MANUSCRIPT.read_text(encoding="utf-8"):
        raise ValueError("Refresh manuscript tables before rendering")
    lines=MANUSCRIPT.read_text(encoding="utf-8").splitlines()
    flow=[]
    table_index=0
    caption=None
    refs=False
    i=0
    while i<len(lines):
        s=lines[i].strip()
        i+=1
        if not s:
            continue
        if s.startswith("<!-- FIGURE:"):
            tag=s.split(":")[1].split()[0]
            fig,cap=FIGURES[tag]()
            flow.append(KeepTogether([Spacer(1,5),fig,para(cap,"caption")]))
        elif s.startswith("<!--"):
            continue
        elif s.startswith("# "):
            flow.append(para(s[2:],"title"))
        elif s.startswith("## "):
            refs=s=="## References"
            flow.append(para(s[3:],"h2"))
        elif s.startswith("### "):
            flow.append(para(s[4:],"h3"))
        elif s.startswith("**Table "):
            caption=s
        elif s.startswith("|"):
            block=[s]
            while i<len(lines) and lines[i].startswith("|"):
                block.append(lines[i]); i+=1
            table_index+=1
            if caption is None:
                raise ValueError("Missing table caption")
            flow.append(table_flow(block,caption,table_index));caption=None
        elif s=="Yousef Abolfathi Roozbahani":
            flow.append(para(s,"author"))
        elif s.startswith("Research manuscript, version"):
            flow.append(para(s,"status"))
        else:
            flow.append(para(s,"ref" if refs else "body"))
    assert table_index==4
    doc=SimpleDocTemplate(str(path),pagesize=A4,leftMargin=50,rightMargin=50,
                          topMargin=49,bottomMargin=48,title="ResumeCert: Budgeted Evidence for Workflow Resumption after External State Changes",
                          author="Yousef Abolfathi Roozbahani",subject="Research manuscript v1.0 — for author and independent review")
    doc.build(flow,onFirstPage=page,onLaterPages=page,canvasmaker=partial(canvas.Canvas,invariant=1))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=PUB/"ResumeCert_Manuscript_v1.pdf")
    args=p.parse_args()
    render(args.output)
    print(args.output)
