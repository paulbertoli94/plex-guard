"""Event-driven Jellyfin -> Radarr/Sonarr monitor. Preview by default."""
import hmac
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from xml.etree import ElementTree

def secret(name):
    return Path('/run/secrets', name).read_text().strip()

def guid(s):
    v = str(s).lower().replace('-', '')
    if not re.fullmatch('[a-f0-9]{32}', v):
        raise ValueError('invalid id')
    return v

USER = guid(secret('profile'))
HOOK = secret('webhook')
assert len(HOOK) >= 32
BASE = {k: os.getenv(k.upper()+'_URL', 'http://127.0.0.1:'+port).rstrip('/')
        for k, port in [('jellyfin','30013'), ('radarr','30025'), ('sonarr','30027')]}
wake = threading.Event()

def api(app, path, body=None):
    if app == 'jellyfin':
        headers = {'Authorization': 'MediaBrowser Client="PlexGuard", Device="TrueNAS", DeviceId="plexguard-watched", Version="1.0", Token="'+secret('jellyfin')+'"'}
    else:
        headers = {'X-Api-Key': ElementTree.parse('/run/secrets/'+app+'.xml').findtext('ApiKey')}
        path = 'api/v3/'+path
    req = urllib.request.Request(BASE[app]+'/'+path, headers=headers)
    if body is not None:
        req.method = 'PUT'
        req.add_header('Content-Type','application/json')
        req.data = json.dumps(body).encode()
    with urllib.request.urlopen(req,timeout=20) as res:
        data = res.read()
        return json.loads(data) if data else None

def item(i):
    return api('jellyfin','Items/'+guid(i)+'?userId='+USER+'&fields=Path,ProviderIds')

def completed(x):
    u = x.get('UserData') or {}
    return (x.get('Type') in ('Movie','Episode') and u.get('Played') is True
            and u.get('PlaybackPositionTicks') == 0 and u.get('PlayCount',0)>0
            and u.get('LastPlayedDate') and x.get('Path'))

def history():
    start = 0
    while True:
        page = api('jellyfin','Items?userId='+USER+'&recursive=true&includeItemTypes=Movie,Episode&isPlayed=true&fields=Path,ProviderIds&enableUserData=true&limit=200&startIndex='+str(start))
        yield from filter(completed,page['Items'])
        start += len(page['Items'])
        if start >= page['TotalRecordCount'] or not page['Items']:
            return

def key(x):
    return guid(x['Id'])+':'+x['UserData']['LastPlayedDate']

def same(a,b):
    return bool(a and b and str(a)==str(b) and str(a)!='0')

def path(row, file):
    return file.get('path') or os.path.join(row['path'],file['relativePath'])

class Library:
    def __init__(self):
        self.cache = {}

    def get(self, app, query):
        if (app,query) not in self.cache:
            self.cache[app,query] = api(app,query)
        return self.cache[app,query]

    def match(self, x):
        p = x['Path']
        ids = x.get('ProviderIds') or {}
        if x['Type']=='Movie':
            candidates = []
            for m in self.get('radarr','movie'):
                if not m.get('hasFile') or not m.get('movieFile'):
                    continue
                exact = path(m,m['movieFile']) == p
                tmdb = same(ids.get('Tmdb'),m.get('tmdbId'))
                if ids.get('Tmdb') and m.get('tmdbId') and not tmdb:
                    continue
                if exact or (tmdb and same(ids.get('Imdb'),m.get('imdbId'))):
                    candidates.append(m)
            return ('radarr',candidates[0]) if len(candidates)==1 else None
        series = self.get('sonarr','series')
        shows = [s for s in series if p.startswith(s['path'].rstrip('/')+'/')]
        if len(shows)!=1:
            if not x.get('SeriesId'):
                return
            sid = guid(x['SeriesId'])
            if sid not in self.cache:
                self.cache[sid] = item(sid).get('ProviderIds',{}).get('Tvdb')
            shows = [s for s in series if same(self.cache[sid],s.get('tvdbId'))]
        if len(shows)!=1:
            return
        show = shows[0]
        suffix = '?seriesId='+str(show['id'])
        candidates = [e for e in self.get('sonarr','episode'+suffix)
                      if e.get('hasFile') and e['seasonNumber']==x.get('ParentIndexNumber')
                      and e['episodeNumber']==x.get('IndexNumber')]
        if len(candidates)!=1:
            return
        e = candidates[0]
        files = [f for f in self.get('sonarr','episodefile'+suffix) if f['id']==e['episodeFileId']]
        if len(files)!=1:
            return
        tvdb = same(ids.get('Tvdb'),e.get('tvdbId'))
        if ids.get('Tvdb') and e.get('tvdbId') and not tvdb:
            return
        if path(show,files[0])==p or tvdb:
            return 'sonarr',e

def connect():
    return sqlite3.connect('/state/events.db',timeout=10)

def sync(db, event, apply):
    lib = Library()
    targets = {'radarr':[], 'sonarr':[]}
    skipped = 0
    if event=='history':
        source = history()
    else:
        x = item(event)
        if not completed(x):
            raise ValueError('completion not confirmed')
        source = [x]
    seen = []
    for x in source:
        marker = key(x)
        if db.execute('select 1 from done where k=?',(marker,)).fetchone():
            continue
        match = lib.match(x)
        if not match:
            skipped += 1
            continue
        app,row = match
        if row['monitored']:
            targets[app].append((row['id'],x))
        seen.append((marker,))
    print('matched',len(seen),'unmatched',skipped,'disable', {a:[i for i,_ in v] for a,v in targets.items()},flush=True)
    if not apply:
        return
    for app,pairs in targets.items():
        ids = []
        for i,x in pairs:
            current = item(x['Id'])
            if not completed(current) or key(current)!=key(x) or current['Path']!=x['Path']:
                raise ValueError('playback changed')
            ids.append(i)
        if not ids:
            continue
        if app=='radarr':
            api(app,'movie/editor',{'movieIds':ids,'monitored':False})
        else:
            api(app,'episode/monitor',{'episodeIds':ids,'monitored':False})
        for i in ids:
            route = 'movie/' if app=='radarr' else 'episode/'
            if api(app,route+str(i))['monitored'] is not False:
                raise RuntimeError('verification failed')
    with db:
        db.executemany('insert or ignore into done values (?)',seen)

def enqueue(event):
    db = connect()
    try:
        with db:
            db.execute('insert or ignore into pending values (?,?,0)',(event,time.time()+3))
    finally:
        db.close()
    wake.set()

def work():
    db = connect()
    while True:
        wake.clear()
        row = db.execute('select * from pending order by due limit 1').fetchone()
        if not row or row[1]>time.time():
            wake.wait(max(0,row[1]-time.time()) if row else None)
            continue
        event,_,n = row
        try:
            sync(db,event,True)
        except Exception as exc:
            print('sync error',type(exc).__name__,getattr(exc,'code',''),n+1,flush=True)
            if n<9:
                with db:
                    db.execute('update pending set due=?,n=n+1 where event=?',(time.time()+min(600,10*2**n),event))
                continue
            print('deferred until next startup reconciliation',flush=True)
        with db:
            db.execute('delete from pending where event=?',(event,))

def accept(data):
    if data.get('NotificationType')!='PlaybackStop' or guid(data.get('UserId'))!=USER:
        return
    if data.get('ItemType') not in ('Movie','Episode') or str(data.get('PlayedToCompletion')).lower()!='true':
        return
    enqueue(guid(data['ItemId']))

class Receiver(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def setup(self):
        super().setup()
        self.connection.settimeout(5)
    def do_POST(self):
        if self.path!='/watched' or not hmac.compare_digest(self.headers.get('X-Watched-Key',''),HOOK):
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length','0'))
            if not 0<size<=65536:
                return self.send_error(413)
            accept(json.loads(self.rfile.read(size)))
        except (ValueError,TypeError,KeyError,AttributeError):
            return self.send_error(400)
        self.send_response(204)
        self.end_headers()

def main():
    db = connect()
    db.executescript('create table if not exists pending(event text primary key,due real,n integer); create table if not exists done(k text primary key);')
    if sys.argv[1:]!=['--serve']:
        return sync(db,'history',False)
    server = HTTPServer((os.environ['BIND_ADDRESS'],39867),Receiver)
    enqueue('history')
    threading.Thread(target=work,daemon=True).start()
    print('PlexGuard watched ready',flush=True)
    server.serve_forever()

if __name__=='__main__':
    main()

