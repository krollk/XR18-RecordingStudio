import unittest,json
from studio.song_forced_quality import assess,supplied_lines,tokens,read_limited

class ResponseRead(unittest.IsolatedAsyncioTestCase):
    async def test_http_response_split_across_network_chunks(self):
        class Stream:
            async def iter_chunked(self,size):
                for part in [b'{"words":',b'[{"start":1,',b'"end":2}]}']:yield part
        self.assertEqual(json.loads(await read_limited(Stream())),{'words':[{'start':1,'end':2}]})
    async def test_oversized_response_is_rejected(self):
        class Stream:
            async def iter_chunked(self,size):yield b'123';yield b'456'
        with self.assertRaises(ValueError):await read_limited(Stream(),5)

class ForcedQuality(unittest.TestCase):
    def test_two_lines_cannot_reuse_the_same_observed_word_intervals(self):
        rows = [{'line_number':n,'text':'Come home'} for n in (1, 2)]
        phrase = [{'text':'Come','start':2,'end':2.25}, {'text':'home','start':2.5,'end':2.8}]
        report = assess(rows, {'words':phrase + phrase}, 0, 4, {})
        self.assertFalse(any(row.get('word_timings') for row in report['lines']))

    def test_short_quantized_function_word_is_not_a_collapsed_slot(self):
        row={'line_number':1,'start_seconds':1,'text':'the world'}
        result=assess([row],{'words':[{'text':'the','start':1,'end':1.019},{'text':'world','start':1.1,'end':1.8}]},0,5,{})
        self.assertTrue(result['lines'][0]['structural_checks_passed'])

    def test_positive_millisecond_fallback_is_rejected(self):
        row={'line_number':1,'start_seconds':1,'text':'hello world'}
        result=assess([row],{'words':[{'text':'hello','start':1,'end':1.001},{'text':'world','start':1.001,'end':1.002}]},0,5,{})
        self.assertFalse(result['lines'][0]['structural_checks_passed'])

    def test_synthetic_spacing_is_rejected_even_with_exact_text(self):
        row={'line_number':1,'start_seconds':1,'text':'one two three four five six seven eight'}
        words=[{'text':t,'start':1+i*.25,'end':1+(i+1)*.25} for i,t in enumerate(row['text'].split())]
        result=assess([row],{'words':words},0,5,{})
        self.assertTrue(result['uniform_timing_rejected'])
        self.assertFalse(result['lines'][0]['structural_checks_passed'])

    def test_collapsed_and_outside_words_never_pass(self):
        row={'line_number':1,'start_seconds':1,'text':'hello world'}
        result=assess([row],{'words':[{'text':'hello','start':1,'end':1},{'text':'world','start':2,'end':6}]},0,5,{})
        self.assertEqual(result['invalid_word_count'],2)
        self.assertFalse(result['lines'][0]['structural_checks_passed'])

    def test_added_fragments_are_excluded_without_mutating_song(self):
        a={'line_number':1,'start_seconds':1,'text':'a whole line'}
        b={'line_number':2,'start_seconds':1.1,'text':'a whole','timing_origin':'detected repeat'}
        song={'arrangement':{'sections':[{'lyrics':[a,b]}]}}
        self.assertEqual(supplied_lines(song),[a]);self.assertEqual(len(song['arrangement']['sections'][0]['lyrics']),2)

    def test_hyphenated_vocals_keep_separate_syllables_for_matching(self):
        self.assertEqual(tokens('Yeah-ah-ah-ah'),['yeah','ah','ah','ah'])

    def test_returning_every_word_is_not_sufficient_to_pass_short_gate(self):
        row={'line_number':1,'start_seconds':1,'text':'hello'}
        result=assess([row],{'words':[{'text':'hello','start':1.2,'end':1.5,'loss':.01}]},0,5,{})
        self.assertTrue(result['lines'][0]['structural_checks_passed'])
        self.assertFalse(result['short_gate_passed']);self.assertFalse(result['independently_calibrated_accuracy'])

    def test_changed_word_sequence_is_rejected(self):
        row={'line_number':1,'start_seconds':1,'text':'hello world'}
        result=assess([row],{'words':[{'text':'goodbye','start':1,'end':2}]},0,5,{})
        self.assertFalse(result['supplied_text_preserved'])
        self.assertFalse(result['lines'][0]['structural_checks_passed'])

if __name__=='__main__':unittest.main()
