"""Source/material and projection contracts; no model or benchmark answers."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from universal_language_core import LanguageCore
from universal_language_core.sources.ud import extract_grammar


class GrammarMaterialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=Path(__file__).resolve().parents[1]/'data'/'langcore-v1.json'
        cls.doc=json.loads(path.read_text(encoding='utf-8'))
        cls.core=LanguageCore.from_dict(cls.doc)

    def test_only_training_material_with_provenance(self):
        sources=self.core.grammar['sources']
        self.assertEqual({s['language'] for s in sources},{'en','zh','de'})
        self.assertTrue(all(s['split']=='train' and len(s['sha256'])==64 for s in sources))
        self.assertTrue(all(s['url'].endswith('-train.conllu') for s in sources))

    def test_unseen_text_remains_unknown_without_fact_permission(self):
        result=self.core.grammar_candidates('zzqxv731901zzqxv')
        self.assertEqual(result['mentions'],[])
        self.assertEqual(result['status'],'ready')
        self.assertNotIn('complete',result)
        self.assertNotIn('actual_positive',result)

    def test_original_coordinates_and_candidates_replay(self):
        for text in ('Do not replace the source.', '如果他沒有來，請保留原文。', 'Er kommt nicht.'):
            result=self.core.grammar_candidates(text)
            self.assertTrue(result['mentions'])
            for row in result['mentions']:
                self.assertEqual(text[row['start']:row['end']],row['text'])
            self.core.grammar_hints(text,result,features=('Polarity','Mood'))
            changed=copy.deepcopy(result);changed['text_sha256']='changed'
            with self.assertRaises(ValueError):self.core.grammar_hints(text,changed,features=('Polarity',))

    def test_changed_material_rejected(self):
        changed=copy.deepcopy(self.doc)
        changed['grammar']['witnesses'][0]['profiles'][0]['count']+=1
        with self.assertRaises(ValueError):LanguageCore.from_dict(changed)

    def test_reviewed_witnesses_are_quarantined_as_data(self):
        for row in self.core.sources['quarantine']['records']:
            self.assertNotIn(row['concept_id'],self.core.resolve(row['lang'],row['surface']))

    def test_build_metadata_does_not_change_semantic_identity(self):
        before=self.core.semantic_identity();old=self.core.built_at
        try:
            self.core.built_at='different build time'
            self.assertEqual(before,self.core.semantic_identity())
        finally:self.core.built_at=old

    def test_training_extractor_and_foreign_heads(self):
        # Opaque surface symbols test the annotation contract, not English rules.
        sentence='1\tqzx\tqzx\tPART\t_\tPolarity=Neg\t2\tadvmod\t_\t_\n2\tvzx\tvzx\tVERB\t_\t_\t0\troot\t_\t_\n'
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sample.conllu';path.write_text(sentence,encoding='utf-8')
            source={'path':str(path),'split':'train','language':'x-test','treebank':'synthetic-contract',
                'release':'test','url':'local:contract','sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
            material=extract_grammar([source])
            self.assertEqual(material['statistics']['x-test']['tokens'],2)
            core=LanguageCore.from_dict({'grammar':material})
            evidence=core.grammar_candidates('qzx')
            hints=core.grammar_hints('qzx',evidence,features=('Polarity',))
            self.assertEqual(hints[0]['common_features'],{'Polarity':'Neg'})
            self.assertEqual(extract_grammar([{**source,'split':'dev'}])['witnesses'],[])
            path.write_text(sentence.replace('\t2\tadvmod','\t9\tadvmod'),encoding='utf-8')
            source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
            with self.assertRaises(ValueError):extract_grammar([source])

    def test_candidate_meet_does_not_promote_missing_features(self):
        # An unannotated alternative blocks promoting the observed negative
        # feature, even when another profile has it. No confidence cutoff.
        text='Do not replace the source.'
        record=self.core.grammar_candidates(text)
        hints=self.core.grammar_hints(text,record,features=('Polarity','Mood'))
        self.assertTrue(any(row['common_features']=={'Polarity':'Neg'} for row in hints))
        self.assertTrue(any(row['unknown_alternatives'] and not row['common_features'] for row in hints))

    def test_material_records_snapshots_and_concurrent_initialization(self):
        from concurrent.futures import ThreadPoolExecutor
        sentence='1\tqzx\tqzx\tPART\t_\tPolarity=Neg\t0\troot\t_\t_\n'
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sample.conllu';path.write_text(sentence,encoding='utf-8')
            source={'path':str(path),'split':'train','language':'x-test','treebank':'contract',
                'release':'test','url':'local:contract','sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
            material=extract_grammar([source]);valid=copy.deepcopy(material)
        core=LanguageCore.from_dict({'grammar':material})
        before=core.grammar_candidates('qzx')
        material['witnesses'][0]['profiles'][0]['count']+=1
        result=core.grammar_candidates('qzx');result['mentions'][0]['profiles'][0]['count']+=1
        snapshot=core.to_dict();snapshot['grammar']['witnesses'][0]['profiles'][0]['count']+=1
        self.assertEqual(core.grammar_candidates('qzx'),before)
        with self.assertRaises(ValueError):core.grammar_hints('qzx',result,features=('Polarity',))
        cold=LanguageCore.from_dict({'grammar':valid})
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies=list(pool.map(cold.grammar_candidates,['qzx']*16))
        self.assertTrue(all(reply==before for reply in replies))


if __name__=='__main__':unittest.main()
