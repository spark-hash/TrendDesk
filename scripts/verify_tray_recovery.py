"""Exercise the Windows launcher's fallback with isolated ports, named handles and user data."""
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.store import Store


def verify():
    compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    with TemporaryDirectory() as tmp, socket.socket() as reserve:
        root=Path(tmp)
        reserve.bind(('127.0.0.1',0))
        port=reserve.getsockname()[1]
        reserve.close()
        profile=root/'profile'
        previous=root/'previous'
        candidate=profile/'confirmed-versions'/'2.0.0'
        source=(ROOT/'scripts/TrendDesk.cs').read_text(encoding='utf8')
        source=source.replace('127.0.0.1:8765',f'127.0.0.1:{port}').replace(r'Local\TrendDesk.',r'Local\Audit'+uuid4().hex+'.')
        source=source.replace('Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TrendDesk")',f'@"{profile}"')
        source=source.replace('Path.Combine(root, "runtime", "python.exe")',f'@"{sys._base_executable}"')
        (root/'Launcher.cs').write_text(source,encoding='utf8')
        dbpath=profile/'data'/'trenddesk.db'
        store=Store(dbpath)
        store.event('SPY',dict(kind='stop',title='测试',detail='历史记录'),90,'active',{},'once')
        before=store.events()
        store.db.close()
        for version,dest in [('1.0.0',previous),('2.0.0',candidate)]:
            program=dest/'program'
            program.mkdir(parents=True)
            verfile=root/'Version.cs'
            verfile.write_text(f'[assembly:System.Reflection.AssemblyVersion("{version}.0")]')
            subprocess.run([str(compiler),'/nologo','/codepage:65001','/target:winexe','/r:System.Windows.Forms.dll',
                            '/r:System.Drawing.dll','/r:System.Web.Extensions.dll','/out:'+str(dest/'TrendDesk.exe'),
                            str(root/'Launcher.cs'),str(verfile)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        # Fail a real SQLite write during the candidate's migration, then let the process exit.
        (candidate/'program/desktop_server.py').write_text(
            "import sqlite3,os,pathlib\np=pathlib.Path(os.environ['TRENDDESK_DATA_DIR'])\n"
            "(p/'attempted').touch()\nwith sqlite3.connect(p/'trenddesk.db') as db:\n"
            " db.execute('DELETE FROM events')\n db.execute('INSERT INTO missing_test_table VALUES (1)')\n")
        (previous/'program/desktop_server.py').write_text(
            "import os,sys,json,threading,http.server\nclass Health(http.server.BaseHTTPRequestHandler):\n"
            " def do_GET(self):\n  self.send_response(200)\n  self.end_headers()\n"
            "  self.wfile.write(json.dumps(dict(app='trenddesk',pid=os.getpid(),version='previous')).encode())\n"
            f"server=http.server.HTTPServer(('127.0.0.1',{port}),Health)\n"
            "threading.Thread(target=lambda:(sys.stdin.readline(),server.shutdown()),daemon=True).start()\nserver.serve_forever()\n")
        exe=str(previous/'TrendDesk.exe')
        with subprocess.Popen([exe,'--no-browser'],creationflags=subprocess.CREATE_NO_WINDOW) as tray:
            try:
                deadline=time.monotonic()+50
                while time.monotonic()<deadline:
                    try:
                        with urlopen(f'http://127.0.0.1:{port}/api/health',timeout=.5) as response:
                            if json.load(response)['version']=='previous':break
                    except OSError:time.sleep(.15)
                else:raise RuntimeError('previous version did not become ready')
                assert (dbpath.parent/'attempted').is_file()
            finally:
                subprocess.run([exe,'--stop'],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
                tray.wait(timeout=15)
        reopened=Store(dbpath)
        try:
            assert before==reopened.events()
            assert reopened.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        finally:reopened.db.close()
        print('candidate migration failed; previous launcher healthy; 1/1 events survived; SQLite ok')


if __name__=='__main__':
    verify()
