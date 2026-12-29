from pathlib import Path
from tempfile import TemporaryDirectory
import re, xml.etree.ElementTree as ET
from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

root=Path(__file__).resolve().parents[1]
guide=root/'docs'/'guide'
_working=TemporaryDirectory(prefix='shiyi-word-images-')
render=Path(_working.name)
font_dir=Path(r'C:\Windows\Fonts')
normal_font=str(font_dir/'msyh.ttc')
bold_font=str(font_dir/'msyhbd.ttc')
def svg_to_png(src):
    x=ET.parse(src).getroot()
    s=2
    im=Image.new('RGB',(int(x.get('width'))*s,int(x.get('height'))*s),'white')
    d=ImageDraw.Draw(im)
    def num(n,a,default=0): return float(n.get(a,default))*s
    for el in x.iter():
        typ=el.tag.rsplit('}',1)[-1]
        if typ=='rect':
            px=num(el,'x');py=num(el,'y')
            w=im.width if el.get('width')=='100%' else num(el,'width')
            h=im.height if el.get('height')=='100%' else num(el,'height')
            box=(int(px),int(py),int(px+w),int(py+h))
            opts={'fill':el.get('fill','white')}
            if el.get('stroke'): opts.update(outline=el.get('stroke'),width=max(1,int(num(el,'stroke-width',1))))
            d.rounded_rectangle(box,radius=int(num(el,'rx')),**opts)
        elif typ=='circle':
            cx,cy,rr=(num(el,k) for k in ('cx','cy','r'))
            d.ellipse((cx-rr,cy-rr,cx+rr,cy+rr),fill=el.get('fill'))
        elif typ=='text':
            tx,ty=num(el,'x'),num(el,'y')
            size=max(12,int(num(el,'font-size',20)))
            ft=ImageFont.truetype(bold_font if el.get('font-weight')=='700' else normal_font,size)
            d.text((tx,ty),el.text or '',fill=el.get('fill'),font=ft,anchor='ms' if el.get('text-anchor')=='middle' else 'ls')
        elif typ=='path':
            data=el.get('d','')
            m=re.match(r'M 570 (\d+\.\d+|\d+)',data)
            if m:
                y=int(float(m.group(1))*s)
                col=el.get('stroke','#555555')
                d.line((570*s,y,612*s,y),fill=col,width=3*s)
                d.line((602*s,y-10*s,612*s,y,602*s,y+10*s),fill=col,width=3*s)
    p=render/(src.stem+'.png')
    im.save(p)
    return p
for f in (guide/'images').glob('*.svg'): svg_to_png(f)

doc=Document()
sec=doc.sections[0]
sec.page_width=Inches(8.27);sec.page_height=Inches(11.69)
sec.top_margin=Inches(.7);sec.bottom_margin=Inches(.7);sec.left_margin=Inches(.8);sec.right_margin=Inches(.8)
width=6.67
for name in ['Normal','Title','Subtitle','Heading 1','Heading 2','Heading 3','List Bullet','List Number','Caption']:
    st=doc.styles[name]
    st.font.name='Microsoft YaHei';st.font.size=Pt(11)
    rpr=st.element.get_or_add_rPr()
    rf=rpr.find(qn('w:rFonts'))
    if rf is None:
        rf=OxmlElement('w:rFonts');rpr.append(rf)
    rf.set(qn('w:eastAsia'),'Microsoft YaHei')
    for k in ('asciiTheme','hAnsiTheme','eastAsiaTheme','cstheme'):
        if qn('w:'+k) in rf.attrib: del rf.attrib[qn('w:'+k)]
doc.styles['Normal'].paragraph_format.line_spacing=1.14
doc.styles['Normal'].paragraph_format.space_after=Pt(5)
for name,size,col in [('Title',26,'241F50'),('Subtitle',14,'46506B'),('Heading 1',19,'241F50'),('Heading 2',15,'4D46AC'),('Heading 3',12,'37465E')]:
    st=doc.styles[name];st.font.size=Pt(size);st.font.bold=name!='Subtitle';st.font.color.rgb=RGBColor.from_string(col)
    st.paragraph_format.keep_with_next=True;st.paragraph_format.space_before=Pt(9);st.paragraph_format.space_after=Pt(5)
for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):
    border.set(qn('w:val'),'nil')
doc.styles['Caption'].font.size=Pt(9);doc.styles['Caption'].font.color.rgb=RGBColor.from_string('62718B')
hp=sec.header.paragraphs[0];hp.text='拾忆  /  新手使用手册';hp.alignment=WD_ALIGN_PARAGRAPH.RIGHT
hp.runs[0].font.size=Pt(9);hp.runs[0].font.color.rgb=RGBColor.from_string('62718B')
fp=sec.footer.paragraphs[0];fp.alignment=WD_ALIGN_PARAGRAPH.CENTER
fp.add_run('第 ')
f=OxmlElement('w:fldSimple');f.set(qn('w:instr'),'PAGE');fp._p.append(f)
fp.add_run(' 页')
doc.core_properties.title='拾忆新手使用手册';doc.core_properties.subject='Windows、Android 与 AI 客户端配置'
doc.core_properties.author='拾忆项目';doc.core_properties.keywords='拾忆, 使用教程, MCP, 同步'

sections=['index','windows','android','account-sync','long-tasks','codex','dsh','dsh-go','usage-rules','other-clients','troubleshooting']
names={'index':'新手入口','windows':'Windows 安装入门','android':'Android 安装入门','account-sync':'注册、登录与同步','long-tasks':'长任务与资料文件','codex':'Codex','dsh':'DeepSeek Harness','dsh-go':'DSH Go','usage-rules':'AI 自动调用与自定义','other-clients':'其他客户端','troubleshooting':'常见问题与备份'}
anchors={x:'chapter_'+x.replace('-','_') for x in sections}
def hyperlink(p,text,url=None,anchor=None):
    el=OxmlElement('w:hyperlink')
    if anchor: el.set(qn('w:anchor'),anchor)
    elif url: el.set(qn('r:id'),p.part.relate_to(url,RT.HYPERLINK,is_external=True))
    else: p.add_run(text);return
    r=OxmlElement('w:r');pr=OxmlElement('w:rPr')
    c=OxmlElement('w:color');c.set(qn('w:val'),'255DB1');pr.append(c)
    u=OxmlElement('w:u');u.set(qn('w:val'),'single');pr.append(u)
    r.append(pr);t=OxmlElement('w:t');t.text=text;r.append(t);el.append(r);p._p.append(el)
def rich(p,text):
    pattern=re.compile(r'(\[([^\]]+)\]\(([^)]+)\)|\*\*([^*]+)\*\*)')
    last=0
    for m in pattern.finditer(text):
        if m.start()>last:p.add_run(text[last:m.start()])
        if m.group(2):
            link=m.group(3)
            if link.startswith('https://'): hyperlink(p,m.group(2),url=link)
            elif link == 'shiyi-dsh-go-setup.py': hyperlink(p,m.group(2),url='https://github.com/Icsya05/ai-personal-memory/blob/main/docs/guide/shiyi-dsh-go-setup.py')
            elif link.split('.')[0] in anchors: hyperlink(p,m.group(2),anchor=anchors[link.split('.')[0]])
            elif link.endswith('.docx'):p.add_run(m.group(2)+'（本文件）')
            else:p.add_run(m.group(2))
        else:p.add_run(m.group(4)).bold=True
        last=m.end()
    if last<len(text):p.add_run(text[last:])
def heading(title,slug,idx):
    p=doc.add_heading(title,1)
    start=OxmlElement('w:bookmarkStart');start.set(qn('w:id'),str(idx));start.set(qn('w:name'),anchors[slug])
    end=OxmlElement('w:bookmarkEnd');end.set(qn('w:id'),str(idx))
    p._p.insert(1,start);p._p.append(end)
    return p
def put_table(rows):
    if not rows:return
    table=doc.add_table(rows=0,cols=len(rows[0]));table.alignment=WD_TABLE_ALIGNMENT.CENTER
    table.style='Table Grid';table.autofit=False
    for i,row in enumerate(rows):
        cells=table.add_row().cells
        for j,val in enumerate(row):
            if len(rows[0])==2:cells[j].width=Inches(2.65 if j==0 else 4.02)
            p=cells[j].paragraphs[0];rich(p,val);cells[j].vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if i==0:
                shd=OxmlElement('w:shd');shd.set(qn('w:fill'),'ECE9FF');cells[j]._tc.get_or_add_tcPr().append(shd)
                for r in p.runs:r.bold=True
        trpr=table.rows[i]._tr.get_or_add_trPr()
        cs=OxmlElement('w:cantSplit');trpr.append(cs)
        if i==0:trpr.append(OxmlElement('w:tblHeader'))
    doc.add_paragraph().paragraph_format.space_after=Pt(0)

doc.add_paragraph('拾忆新手使用手册',style='Title')
doc.add_paragraph('从下载安装，到跨设备同步和 AI 接入',style='Subtitle')
doc.add_paragraph('面向 preview.8 候选及对应发布版本。请优先查看 Releases 与版本说明；尚未公开或尚未真实验证的入口均会注明。')
doc.add_heading('按你的需要选择教程',2)
for slug in sections:
    p=doc.add_paragraph(style='List Bullet');hyperlink(p,names[slug],anchor=anchors[slug])
p=doc.add_paragraph();hyperlink(p,'GitHub 仓库与下载',url='https://github.com/Icsya05/ai-personal-memory')
doc.add_paragraph('本手册的示例账号、记忆及配置占位值均为虚构。图示以按钮文字定位，实际版本位置可能有轻微变化。')

for idx,slug in enumerate(sections,1):
    if idx==1:doc.add_page_break()
    lines=(guide/(slug+'.md')).read_text(encoding='utf-8').splitlines()
    in_code=False; pending_table=[]
    for line_idx, ln in enumerate(lines):
        if ln.startswith('|'):
            vals=[v.strip() for v in ln.strip('|').split('|')]
            if not all(re.fullmatch(r'[-: ]+',v) for v in vals):pending_table.append(vals)
            continue
        if pending_table:put_table(pending_table);pending_table=[]
        if ln.startswith('~~~'):
            in_code=not in_code;continue
        if in_code:
            p=doc.add_paragraph();p.paragraph_format.space_after=Pt(0);p.paragraph_format.line_spacing=1.05
            p.paragraph_format.left_indent=Inches(.14)
            p.paragraph_format.keep_with_next=(line_idx + 1 < len(lines) and not lines[line_idx + 1].startswith("~~~"))
            r=p.add_run(ln or ' ');r.font.name='Consolas';r.font.size=Pt(9.0);r.font.color.rgb=RGBColor.from_string('2A3850')
            shd=OxmlElement('w:shd');shd.set(qn('w:fill'),'F2F4F9');p._p.get_or_add_pPr().append(shd)
            continue
        if not ln.strip(): continue
        if ln.startswith('# '):heading(ln[2:],slug,idx);continue
        if ln.startswith('## '):doc.add_heading(ln[3:],2);continue
        if ln.startswith('### '):doc.add_heading(ln[4:],3);continue
        m=re.fullmatch(r'!\[([^\]]+)\]\(([^)]+)\)',ln)
        if m:
            f=(guide/m.group(2)).resolve()
            if f.suffix=='.svg':f=render/(f.stem+'.png')
            if f.exists():
                with Image.open(f) as im:
                    max_w=min(width,4.3 if f.name=='recovery-code-demo.png' else 5.85); max_h=3.9 if f.name=='recovery-code-demo.png' else 4.5; ar=im.height/im.width
                    iw=min(max_w,max_h/ar)
                p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.keep_with_next=True
                p.add_run().add_picture(str(f),width=Inches(iw))
                c=doc.add_paragraph(m.group(1),style='Caption');c.alignment=WD_ALIGN_PARAGRAPH.CENTER
            continue
        if ln.startswith('- '):
            p=doc.add_paragraph(style='List Bullet');rich(p,ln[2:]);continue
        if re.match(r'^\d+\.\s',ln):
            p=doc.add_paragraph();p.paragraph_format.left_indent=Inches(.1)
            rich(p,ln);continue
        p=doc.add_paragraph();rich(p,ln)
    if pending_table:put_table(pending_table)
out=guide/'Shiyi-User-Guide.docx'
doc.save(out)
print(f'Guide prepared: {out.name}, {out.stat().st_size} bytes; sections={len(sections)}')