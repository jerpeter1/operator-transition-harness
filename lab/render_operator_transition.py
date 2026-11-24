"""Render the already-sanitized transition manifest on macOS; no network or lab access."""
import argparse
from decimal import Decimal
from html import escape
from pathlib import Path
import re
import subprocess as sp
from tempfile import TemporaryDirectory
from textwrap import wrap

from operator_transition_replay import strict_json, validate_manifest


def run(*args, **kwargs):
    return sp.run(args, check=True, **kwargs)


def text(x, y, value, size, fill='#eef4f9', weight='400', font='DejaVu Sans'):
    return (f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}">{escape(value)}</text>')


def rect(x, y, w, h, fill, rx=0, stroke='none'):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'


def lines(x, y, phrase, width, size, fill, weight='400'):
    return ''.join(text(x, y+i*(size+11), s, size, fill, weight) for i,s in enumerate(wrap(phrase,width)))


def svg(s, pos, total):
    accent = {'lvms':'#ffce83', 'gitops':'#79e1e0'}.get(s['chapter'], '#a0c6fc')
    bg, dim, card, white = '#101a26', '#aebed0', '#182636', '#eef4f9'
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">',
           rect(0,0,1920,1080,bg),rect(0,0,1920,9,accent),
           text(78,75,'OPERATOR LAB  /  HISTORICAL REPLAY',27,accent,'700'),
           text(1430,75,f'TIME COMPRESSED  ·  {pos+1:02}/{total:02}',24,dim),
           rect(78,105,1764,2,'#34475b'),
           text(78,169,({'gitops':'GITOPS','lvms':'LVMS'}.get(s['chapter'],'GITOPS + LVMS'))+'  /  '+s['phase'],26,accent,'700'),
           text(78,246,s['title'],60,white,'700'),
           lines(80,311,s['subtitle'],95,33,dim),
           text(78,391,s['date'],26,dim),
           rect(77,443,820,378,card,23,'#33465a'),rect(925,443,918,378,card,23,'#33465a')]
    if s['node_count']:
        out += [text(115,507,'TOPOLOGY IN THIS SCENE',23,dim,'700')]
        for i in range(3):
            x=115+i*246
            on=i<s['node_count']; color=accent if on else '#76889a'
            detail = 'Original' if i==0 else ('Added' if on else 'Not yet added')
            out += [rect(x,554,212,191,'#263a4b' if on else '#142131',15,color),
                    rect(x+22,583,28,22,color,4),rect(x+22,613,28,5,color,2),
                    text(x+22,674,f'Node {i+1}',30,color,'700'),text(x+22,716,detail,19,dim)]
        out.append(text(115,784,'Node boxes show the stage, not a live readiness feed.',20,dim))
    else:
        out += [text(115,507,'WHAT WE FOLLOW',23,dim,'700'),
                rect(115,545,742,99,'#203646',14),text(141,587,'GITOPS',27,'#79e1e0','700'),
                text(141,622,'Application revision and HTTP observation',25,white),
                rect(115,670,742,99,'#203646',14),text(141,711,'LVMS',27,'#ffce83','700'),
                text(141,747,'Original volume and acknowledged records',25,white)]
    out += [text(972,507,s['metric'],23,accent,'700'),lines(972,605,s['value'],30,54,white,'700'),
            lines(972,705,s['detail'],55,27,dim),
            rect(78,862,1764,4,'#34475b',2),rect(78,862,1764*(pos+1)/total,4,accent,2),
            text(78,909,'RECONSTRUCTED FROM LAB OBSERVATIONS  /  NOT LIVE FOOTAGE',22,dim),'</svg>']
    return ''.join(out)


def cues(narration):
    return [part for sentence in re.split(r'(?<=[.!?])\s+', narration)
            for part in wrap(sentence, width=102, break_long_words=False, break_on_hyphens=False)]


def captions(entries):
    def clock(t):
        ms = round(t*1000)
        return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'
    return '\n'.join(f'{i}\n{clock(lo)} --> {clock(hi)}\n{line}\n'
                     for i,(lo,hi,line) in enumerate(entries,1))


def transcript(manifest):
    out = [f"# {manifest['title']}", 'Replay of two separate recorded lab runs. Visuals are reconstructed and time-compressed.', '']
    t=0
    for s in manifest['scenes']:
        out += [f"## {t//60:02d}:{t%60:02d} · {s['title']}", s['date'], '', s['subtitle'], '',
                f"**{s['value']}** — {s['detail']}", '', s['narration'].replace('L V M S','LVMS'), '',
                'Evidence: '+', '.join(s['sources']), '']
        t+=s['duration_s']
    out += ['## Evidence index', 'Digests identify original private receipts; the receipt bodies are not distributed.', '']
    out += [f"- {k}: {v['label']} (`{v['sha256']}`)" for k,v in manifest['sources'].items()]
    return '\n'.join(out)+'\n'


def render(manifest, output, voice):
    validate_manifest(manifest)
    scenes = manifest['scenes']
    output.mkdir(exist_ok=False)
    en = ['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y']
    with TemporaryDirectory(prefix='transition-render-') as folder:
        folder = Path(folder)
        videos, audio, entries = [], [], []
        start = Decimal(0)
        for i,s in enumerate(scenes):
            art=folder/f'card{i}.svg'; png=art.with_suffix('.png'); video=art.with_suffix('.mp4')
            art.write_text(svg(s,i,len(scenes)),encoding='utf-8')
            run('rsvg-convert','-o',str(png),str(art))
            local, wavs = [], []
            cursor = Decimal(0)
            for j,line in enumerate(cues(s['narration'])):
                src=folder/f'voice{i}-{j}.aiff'; wav=src.with_suffix('.wav')
                run('say','-v',voice,'-r','166','-o',str(src),line)
                delay='400' if not j else '175'
                run(*en,'-i',str(src),'-af',f'adelay={delay}:all=1','-ar','48000','-ac','1',str(wav))
                sec=Decimal(run('ffprobe','-v','error','-show_entries','stream=duration','-of','csv=p=0',str(wav),capture_output=True,text=True).stdout.strip())
                local.append((cursor+Decimal(delay)/1000,cursor+sec,line.replace('L V M S','LVMS')))
                cursor+=sec
                wavs.append(wav)
            span=Decimal(s['duration_s'])
            speed = max(Decimal(1), cursor / (span-Decimal('0.4')))
            if speed > Decimal('1.10'):
                raise ValueError(f"Narration overruns scene {s['id']}; shorten the script")
            local = [(lo/speed,hi/speed,line) for lo,hi,line in local]
            sub=folder/'card.srt'; sub.write_text(captions(local),encoding='utf-8')
            concat=folder/'voice.txt'; concat.write_text(''.join(f"file '{x.name}'\n" for x in wavs))
            track=folder/f'voice{i}.wav'
            run(*en,'-f','concat','-safe','0','-i',str(concat),'-af',f'atempo={speed:.8f},apad','-t',str(span),str(track))
            run(*en,'-loop','1','-framerate','24','-i',png.name,'-t',str(span),
                '-vf',"subtitles=card.srt:force_style='FontName=DejaVu Sans,FontSize=18,Alignment=2,MarginV=19,BorderStyle=3,Outline=7,Shadow=0,OutlineColour=&H90101A26'",
                '-c:v','libx264','-preset','veryfast','-tune','stillimage','-pix_fmt','yuv420p','-crf','20',video.name,cwd=folder)
            entries.extend((start+lo,start+hi,line) for lo,hi,line in local)
            start+=span
            videos.append(video); audio.append(track)
            print(f"Rendered {i+1}/{len(scenes)} {s['id']}",flush=True)
        for name,listing in [('video',videos),('audio',audio)]:
            (folder/f'{name}.txt').write_text(''.join(f"file '{x.name}'\n" for x in listing))
        srt=output/'operator-transition.srt'; srt.write_text(captions(entries),encoding='utf-8')
        (output/'transcript.md').write_text(transcript(manifest),encoding='utf-8')
        run(*en,'-f','concat','-safe','0','-i',str(folder/'video.txt'),'-f','concat','-safe','0','-i',str(folder/'audio.txt'),
            '-map','0:v','-map','1:a','-c:v','copy','-c:a','aac','-b:a','128k','-af','loudnorm=I=-17:TP=-1.5:LRA=9',
            '-movflags','+faststart','-metadata','title=GitOps and LVMS through topology transition',str(output/'operator-transition.mp4'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--voice',default='Samantha')
    args=parser.parse_args()
    render(strict_json(args.manifest.read_bytes()),args.output.resolve(),args.voice)


if __name__=='__main__':
    main()
