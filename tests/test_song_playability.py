import copy
import unittest
from studio.song_playability import grid_from,bar_position,align_rows,chord_symbol,apply_plan


class Playability(unittest.TestCase):
    def test_tail_does_not_move_while_extending_and_endpoint_matches_audio(self):
        grid,report=grid_from({'downbeats':[.3+2*i for i in range(9)]},23.1,'4/4')
        self.assertAlmostEqual(grid[-1],23.1)
        self.assertEqual(report['measured_bar_intervals'],8)
        self.assertEqual(report['estimated_tail_bars'],3)
        self.assertAlmostEqual(bar_position(grid,23.1),11)

    def test_missing_repeat_does_not_move_later_phrase(self):
        song={'arrangement':{'sections':[{'lyrics':[{'text':'Hello world','start_seconds':10},
            {'text':'Hello world','start_seconds':30}]}]}}
        output={'words':[{'type':'word','text':'Hello','start':30.2,'end':30.5},
                         {'type':'word','text':'world','start':30.6,'end':31}]}
        report=align_rows(song,output,40)
        self.assertEqual(report[0]['status'],'source_estimate')
        self.assertEqual(song['arrangement']['sections'][0]['lyrics'][0]['start_seconds'],10)
        self.assertEqual(report[1]['status'],'audio_estimate')
        self.assertEqual(report[1]['start_seconds'],30.2)
        first, second = song['arrangement']['sections'][0]['lyrics']
        self.assertFalse(first.get('word_timings'))
        self.assertEqual(second.get('word_timings'), [
            {'text':'Hello', 'start_seconds':30.2, 'end_seconds':30.5},
            {'text':'world', 'start_seconds':30.6, 'end_seconds':31},
        ])

    def test_missed_opening_is_covered_without_moving_measured_downbeats(self):
        measured=[13.27+1.72*i for i in range(12)]
        grid,report=grid_from({'downbeats':measured},36,'4/4')
        self.assertEqual(grid[0],0)
        self.assertEqual(grid[report['estimated_head_bars']:report['estimated_head_bars']+12],measured)
        self.assertEqual(report['measured_bar_intervals'],11)
        self.assertEqual(report['estimated_tail_start_seconds'],measured[-1])
        self.assertEqual(grid[-1],36)
        self.assertTrue(all(b>a for a,b in zip(grid,grid[1:])))

    def test_zero_length_word_cannot_be_accepted(self):
        song={'arrangement':{'sections':[{'lyrics':[{'text':'Hello world','start_seconds':10}]}]}}
        output={'words':[{'type':'word','text':'Hello','start':10,'end':10},
                         {'type':'word','text':'world','start':10.6,'end':11}]}
        self.assertEqual(align_rows(song,output,40)[0]['status'],'source_estimate')

    def test_alternative_preserves_good_primary_and_never_splices_words(self):
        song={'arrangement':{'sections':[{'lyrics':[{'text':'Hello world','start_seconds':10},
            {'text':'Good morning','start_seconds':20},{'text':'Never splice','start_seconds':30}]}]}}
        word=lambda t,s:{'type':'word','text':t,'start':s,'end':s+.3}
        output={'words':[word('Hello',10),word('world',10.4),word('Never',30)],
            'alternatives':[{'provider':'independent','words':[word('Hello',11),word('world',11.4),
                word('Good',20.2),word('morning',20.6),word('splice',30.4)]}]}
        checked=align_rows(song,output,40)
        self.assertEqual(checked[0]['start_seconds'],10)
        self.assertEqual(checked[1]['start_seconds'],20.2)
        self.assertEqual(checked[1]['timing_provider'],'independent')
        self.assertEqual(checked[2]['status'],'source_estimate')

    def test_prefix_repeat_cannot_claim_the_same_cloud_words_twice(self):
        song={'arrangement':{'sections':[{'lyrics':[{'text':'A bright day','start_seconds':10},
            {'text':'A bright day begins','start_seconds':12.5}]}]}}
        output={'words':[{'type':'word','text':w,'start':12.7+i*.2,'end':12.85+i*.2}
            for i,w in enumerate(['A','bright','day','begins'])]}
        report=align_rows(song,output,20)
        self.assertEqual(report[0]['status'],'source_estimate')
        self.assertEqual(report[0]['start_seconds'],10)
        self.assertEqual(report[1]['status'],'audio_estimate')

    def test_identical_source_occurrences_with_one_shared_transcript_hit_stay_line_only(self):
        rows = [{'line_number':i, 'text':'Here again', 'start_seconds':10} for i in (1, 2)]
        song = {'arrangement':{'sections':[{'lyrics':rows}]}}
        align_rows(song, {'words':[{'type':'word','text':'Here','start':10,'end':10.3},
                                   {'type':'word','text':'again','start':11,'end':11.2}]}, 20)
        self.assertFalse(any(r.get('word_timings') for r in rows))

    def test_hyphenated_source_matches_compound_word_without_moving_onset(self):
        song={'arrangement':{'sections':[{'lyrics':[{'text':'Ego-loaded and ready','start_seconds':10}]}]}}
        output={'words':[{'type':'word','text':'Egoloaded','start':10.2,'end':11},
            {'type':'word','text':'and','start':11.1,'end':11.3},{'type':'word','text':'ready','start':11.4,'end':12}]}
        row=align_rows(song,output,20)[0]
        self.assertEqual(row['status'],'audio_estimate')
        self.assertEqual(row['start_seconds'],10.2)
        self.assertFalse(song['arrangement']['sections'][0]['lyrics'][0].get('word_timings'))

    def test_chord_inversion_uses_interval_not_literal_degree(self):
        self.assertEqual(chord_symbol('B:maj/3'),'B/D#')
        self.assertEqual(chord_symbol('C:min/b3'),'Cm/D#')
        self.assertIsNone(chord_symbol('N'))

    def test_source_clock_drift_uses_unique_phrases_and_rejects_outlier(self):
        lines=[];words=[]
        for i in range(10):
            t=20+i*20;start=t*.98+.5 if i!=4 else t+40
            lines.append({'text':f'Unique phrase number {i}','start_seconds':t})
            for j,text in enumerate(['Unique','phrase','number',str(i)]):
                words.append({'type':'word','text':text,'start':start+j*.2,'end':start+j*.2+.15})
        words.sort(key=lambda w:w['start'])
        song={'arrangement':{'sections':[{'lyrics':lines}]}}
        report=align_rows(song,{'words':words},300)
        fit=report[0]['source_clock']
        self.assertAlmostEqual(fit['scale'],.98)
        self.assertAlmostEqual(fit['offset_seconds'],.5)
        self.assertEqual(report[-1]['status'],'audio_estimate')
        self.assertEqual(report[4]['status'],'source_estimate')

    def test_chord_sustain_is_split_and_source_is_unchanged(self):
        original={'meter':'4/4','arrangement':{'sections':[
            {'id':'a','name':'Intro','lyrics':[],'chords':[]},
            {'id':'b','name':'Verse','lyrics':[],'chords':[]}]}}
        before=copy.deepcopy(original)
        song,_=apply_plan(original,{'downbeats':[2*i for i in range(9)]},
            {'chord_segments':[{'chord':'E:maj','start_time':7,'end_time':11}]},
            {'words':[]},{'decoded_duration_seconds':18},
            {'sections':[{'id':'a','start_index':0},{'id':'b','start_index':4}]})
        self.assertEqual(original,before)
        a,b=song['arrangement']['sections']
        self.assertEqual(a['chords'][0]['duration_beats'],2)
        self.assertEqual(b['chords'][0]['bar'],1)
        self.assertEqual(b['chords'][0]['duration_beats'],6)


if __name__=='__main__':unittest.main()
