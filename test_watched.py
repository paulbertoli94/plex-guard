import unittest,os,sqlite3
from unittest.mock import patch,Mock
with patch('pathlib.Path.read_text',return_value='a'*32):
    from plexguard import watched as w

class Test(unittest.TestCase):
    def test_filter(self):
        data=dict(NotificationType='PlaybackStop',UserId=w.USER,ItemId='b'*32,ItemType='Movie',PlayedToCompletion='True')
        with patch.object(w,'enqueue') as q:
            for diff in [dict(UserId='c'*32),dict(PlayedToCompletion=False),dict(ItemType='Audio'),dict(NotificationType='PlaybackStart')]:
                w.accept({**data,**diff})
            q.assert_not_called()
            w.accept(data)
            q.assert_called_once_with('b'*32)
    def test_partial(self):
        x={'Type':'Episode','Path':'/one','UserData':dict(Played=True,PlayCount=1,LastPlayedDate='today',PlaybackPositionTicks=10)}
        self.assertFalse(w.completed(x))
        x['UserData']['PlaybackPositionTicks']=0
        self.assertTrue(w.completed(x))
    def test_ids(self):
        lib=w.Library()
        row={'hasFile':True,'movieFile':{'path':'/renamed'},'tmdbId':12,'imdbId':'tt1234'}
        lib.cache['radarr','movie']=[row]
        x=dict(Type='Movie',Path='/one',ProviderIds=dict(Tmdb='12',Imdb='tt1234'))
        self.assertEqual(lib.match(x),('radarr',row))
        x['ProviderIds']['Tmdb']='13'
        self.assertIsNone(lib.match(x))
    def test_retry(self):
        db=sqlite3.connect(':memory:')
        db.executescript("create table pending(event text primary key,due real,n integer);insert into pending values ('history',0,0)")
        with patch.object(w,'connect',return_value=db),patch.object(w,'sync',side_effect=TimeoutError),patch.object(w.wake,'wait',side_effect=StopIteration):
            with self.assertRaises(StopIteration):w.work()
        self.assertEqual(db.execute('select n from pending').fetchone(),(1,))
