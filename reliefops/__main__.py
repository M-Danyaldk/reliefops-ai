import os,sys
from pathlib import Path
from .service import Service
from .reports import text_report,save_reports

def main():
    if len(sys.argv)!=2:
        print('Usage: python -m reliefops input.txt',file=sys.stderr);return 2
    try:
        raw=Path(sys.argv[1]).read_bytes().decode('utf-8-sig');s=Service().ingest(raw);print(text_report(s));base=save_reports(s,os.getenv('RELIEFOPS_OUTPUT','data/reports'));print(f'Saved: {base}.txt and .json');return 1 if s['latest_run']['status']=='failed' else 0
    except Exception as e:print(f'Error: {e}',file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
