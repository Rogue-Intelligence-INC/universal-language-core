import copy
import unittest
from universal_language_core.distinctions import (
    distinction_frame, replay_distinctions, couple_distinctions, entails_usage, scope_effect)


class DistinctionTests(unittest.TestCase):
    def frame(self, text='X', identity=None, usage=None, scopes=None, complete=True):
        return distinction_frame(text,'source','r',[
            {'id':'n','start':0,'end':len(text),'identity':identity or [],'usage':usage or []}],
            scopes or [],complete=complete)

    def test_candidate_relations_couple_without_guessing_unknown(self):
        frame=self.frame(identity=['entity','literal'],usage=['participant','filter'])
        result=couple_distinctions(frame,[{'id':'n','identity':['literal'],'usage':['filter']}])
        self.assertEqual(result['nodes'][0]['candidates'],[['literal','filter']])
        self.assertFalse(entails_usage(result,'n',['participant']))
        self.assertFalse(entails_usage(couple_distinctions(self.frame()),'n',['background','assertion','operand']))

    def test_conflicting_constraints_and_incomplete_frames_cannot_authorize(self):
        frame=self.frame(identity=['entity'],usage=['participant'])
        result=couple_distinctions(frame,[{'id':'n','identity':['literal'],'usage':['filter']}])
        self.assertEqual(result['nodes'][0]['status'],'conflict')
        frame=self.frame(identity=['text'],usage=['assertion'],complete=False)
        self.assertFalse(entails_usage(couple_distinctions(frame),'n',['assertion']))

    def test_scope_modality_is_not_flattened_and_negation_composes(self):
        def scope(i,a,b,state='asserted',polarity='positive'):
            return {'id':i,'start':a,'end':b,'state':[state],'polarity':[polarity]}
        frame=self.frame('abcdef',scopes=[scope('root',0,6),scope('if',2,6,'hypothetical')])
        self.assertFalse(scope_effect(frame,0,6)['actual_positive'])
        self.assertTrue(scope_effect(frame,0,2)['actual_positive'])
        frame=self.frame('abcdef',scopes=[scope('outer',0,6,polarity='negative'),scope('inner',1,6,polarity='negative')])
        self.assertTrue(scope_effect(frame,2,6)['actual_positive'])
        frame=self.frame('abcdef',scopes=[scope('root',0,6),scope('a',0,2,polarity='negative'),scope('b',4,6,polarity='negative')])
        self.assertFalse(scope_effect(frame,0,6)['actual_positive'])

    def test_origins_revisions_coordinates_and_scope_operators_are_replayed(self):
        frame=self.frame('原文')
        self.assertTrue(replay_distinctions(frame,'原文','source','r'))
        self.assertFalse(replay_distinctions(frame,'原文','source','other'))
        forged=copy.deepcopy(frame);forged['nodes'][0]['text']='改写'
        self.assertFalse(replay_distinctions(forged,'原文','source','r'))
        with self.assertRaises(ValueError):scope_effect(frame,0,0)

    def test_combining_marks_cannot_be_cut_and_foreign_types_are_rejected(self):
        with self.assertRaises(ValueError):
            distinction_frame('e\u0301','s','r',[{'id':'n','start':0,'end':1,'identity':['entity'],'usage':['participant']}])
        with self.assertRaises(ValueError):self.frame(identity=['foreign'])

    def test_crossing_or_duplicate_scope_operators_are_not_silently_dropped(self):
        scope={'id':'a','start':0,'end':4,'state':['quoted'],'polarity':['positive']}
        with self.assertRaises(ValueError):self.frame('abcdef',scopes=[scope,{**scope,'id':'b'}])
        with self.assertRaises(ValueError):self.frame('abcdef',scopes=[scope,{**scope,'id':'b','start':2,'end':6}])

    def test_protocol_returns_proposals_not_emit_rights(self):
        from universal_language_core import LanguageCore
        from universal_language_core.adapters.protocol import handle
        response=handle(LanguageCore(),{'op':'distinctions','text':'A','origin':'source','revision':'r',
            'nodes':[{'id':'n','start':0,'end':1,'identity':['text'],'usage':['assertion']}],
            'scopes':[{'id':'s','start':0,'end':1,'state':['hypothetical'],'polarity':['positive']}],
            'complete':True,'target':{'start':0,'end':1}})
        self.assertTrue(response['ok'])
        self.assertFalse(response['result']['scope_effect']['actual_positive'])
        self.assertNotIn('emit',response['result'])


if __name__=='__main__':unittest.main()
