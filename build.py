from pathlib import Path
import json
ROOT=Path(__file__).resolve().parent

def build(editions=None, output=None):
    if editions is None: editions=[json.loads((ROOT/'edition.json').read_text(encoding='utf-8'))]
    output=Path(output or ROOT/'site'/'index.html')
    output.parent.mkdir(parents=True,exist_ok=True)
    # Escape less-than to prevent JSON closing script tags.
    data=json.dumps(editions,ensure_ascii=False).replace('<','\\u003c')
    page=(ROOT/'template.html').read_text(encoding='utf-8').replace('__DATA__',data)
    tmp=output.with_suffix('.tmp');tmp.write_text(page,encoding='utf-8');tmp.replace(output)
    return output
if __name__=='__main__': print(build())
