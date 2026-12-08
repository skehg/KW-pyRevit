import ast
import os
import re
import sys
import unittest


COMMAND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, COMMAND_DIR)

import composition_engine as engine
from rule_model import operation, selection, validate_composition


class CompositionPreviewTests(unittest.TestCase):
    def evaluate(self, operations, source='a-b-c', params=None, seeds=None, row=0):
        composition = {'version': 1, 'operations': operations}
        warnings = []
        result = engine.evaluate_composition(
            source, composition, params or {}, lambda value: value.split('-'),
            seeds or {}, row, warnings)
        return result, warnings

    def test_range_join_and_literal_braces(self):
        operations = [
            operation('text', text='{'),
            operation('source',
                      selections=[selection(
                          'range',
                          start={'direction': 'start', 'index': 1},
                          end={'direction': 'start', 'index': 3})],
                      separator=' '),
            operation('text', text='}'),
        ]
        self.assertEqual(('{a b c}', []), self.evaluate(operations))

    def test_original_parameter_counter_and_text(self):
        operations = [
            operation('original'),
            operation('text', text='-'),
            operation('parameter', parameter='Mixed Parameter', case='upper'),
            operation('text', text='-'),
            operation('counter', start='AbC', increment=0, case='lower'),
        ]
        params = {
            'orig': 'source',
            'Mixed Parameter': 'mixed',
            'counter': 'AbC',
        }
        self.assertEqual(('source-MIXED-abc', []),
                         self.evaluate(operations, 'source', params))

    def test_original_supports_increment_and_sequence(self):
        operations = [
            operation('original', progression={'kind': 'inc', 'step': 2}),
        ]
        self.assertEqual(('RM11', []), self.evaluate(operations, 'RM09'))

        operations[0]['progression'] = {'kind': 'seq', 'step': 3}
        self.assertEqual(('RM15', []), self.evaluate(
            operations, 'RM12', seeds={'orig': 'RM09'}, row=2))

    def test_end_and_following_positions(self):
        operations = [
            operation('source',
                      selections=[selection(
                          'range',
                          start={'direction': 'end', 'index': 2},
                          end={'direction': 'end', 'index': 1})],
                      separator=' '),
        ]
        self.assertEqual(('b c', []), self.evaluate(operations))
        operations = [
            operation('source',
                      selections=[selection(
                          'range',
                          start={'direction': 'start', 'index': 2},
                          end={'direction': 'following', 'count': 1})],
                      separator='/'),
        ]
        self.assertEqual(('b/c', []), self.evaluate(operations))

    def test_numeric_alpha_prefixed_and_negative_progression(self):
        operations = [
            operation('source',
                      selections=[selection(
                          'single',
                          position={'direction': 'start', 'index': 1})],
                      progression={'kind': 'inc', 'step': 2}),
        ]
        for source, expected in [('009', '011'), ('A', 'C'), ('Z', 'AB'),
                                 ('RM09', 'RM11')]:
            with self.subTest(source=source):
                self.assertEqual((expected, []), self.evaluate(operations, source))

        operations[0]['progression'] = {'kind': 'inc', 'step': -2}
        self.assertEqual(('RM07', []), self.evaluate(operations, 'RM09'))

    def test_sequence_seed_and_blank_warning(self):
        operations = [
            operation('source',
                      selections=[selection(
                          'single',
                          position={'direction': 'start', 'index': 1})],
                      progression={'kind': 'seq', 'step': 2}),
        ]
        result, warnings = self.evaluate(
            operations, 'A-b-c', seeds={'val1': 'A'}, row=2)
        self.assertEqual('E', result)
        self.assertEqual([], warnings)

        result, warnings = self.evaluate(
            operations, '???-b-c', seeds={'val1': ''}, row=2)
        self.assertEqual('???', result)
        self.assertEqual(1, len(warnings))

    def test_missing_source_position_is_blank(self):
        operations = [
            operation('source',
                      selections=[selection(
                          'single',
                          position={'direction': 'start', 'index': 5})]),
        ]
        self.assertEqual(('', []), self.evaluate(operations, 'a-b-c'))

    def test_repeated_counters_use_one_supplied_row_value(self):
        operations = [
            operation('counter', start='RM03', increment=1),
            operation('text', text='/'),
            operation('counter', start='RM03', increment=1),
        ]
        params = {'counter': 'RM03'}
        self.assertEqual(('RM03/RM03', []),
                         self.evaluate(operations, 'a-b-c', params))

    def test_mixed_range_and_single_selection_join(self):
        operations = [
            operation(
                'source',
                selections=[
                    selection('range',
                              start={'direction': 'start', 'index': 1},
                              end={'direction': 'start', 'index': 3}),
                    selection('single',
                              position={'direction': 'end', 'index': 1}),
                ],
                separator='-'),
        ]
        self.assertEqual(('a-b-c-c', []),
                         self.evaluate(operations, 'a-b-c'))

    def test_parameter_value_can_be_tokenized_and_grouped(self):
        operations = [
            operation(
                'parameter',
                parameter='Description',
                tokenize=True,
                delimiters='/',
                selections=[
                    selection('range',
                              start={'direction': 'start', 'index': 1},
                              end={'direction': 'start', 'index': 2}),
                    selection('single',
                              position={'direction': 'end', 'index': 1}),
                ],
                separator='-'),
        ]
        self.assertEqual(('A-B-D', []), self.evaluate(
            operations, params={'Description': 'A/B/C/D'}))

    def test_tokenized_parameter_supports_progression(self):
        operations = [
            operation(
                'parameter',
                parameter='Mark',
                tokenize=True,
                delimiters='-',
                selections=[
                    selection('single',
                              position={'direction': 'start', 'index': 2}),
                ],
                progression={'kind': 'inc', 'step': 2}),
        ]
        self.assertEqual(('RM11', []), self.evaluate(
            operations, params={'Mark': 'Area-RM09'}))

        operations[0]['progression'] = {'kind': 'seq', 'step': 3}
        refs = engine._sequence_source_refs({
            'version': 1, 'operations': operations})
        self.assertEqual(['ptoken0'], refs)
        self.assertEqual(('RM15', []), self.evaluate(
            operations, params={'Mark': 'Area-RM12'},
            seeds={'ptoken0': 'RM09'}, row=2))

    def test_empty_composition_is_not_using_counter(self):
        self.assertFalse(engine._composition_uses_counter(
            {'version': 1, 'operations': []}))

    def test_default_and_custom_tokenizers(self):
        self.assertEqual(['a', 'b', 'c'], engine.tokenize(' a-b_c '))
        self.assertEqual([], engine.tokenize(None))
        self.assertEqual(['a', 'b', 'c'],
                         engine.build_tokenizer('.+')(' a.+b..c '))

    def test_counter_generator_formats_and_invalid_input(self):
        for start, step, expected in (
                ('009', '2', '013'), ('z', '1', 'ab'),
                ('RM09', '2', 'RM13'), ('A', '0', 'A')):
            generator, error = engine.build_counter_generator(start, step)
            self.assertIsNone(error)
            self.assertEqual(expected, generator(2))
        for start, step in (('', '1'), ('A', '-1'), ('A', 'x'), ('??', '1')):
            generator, error = engine.build_counter_generator(start, step)
            self.assertIsNone(generator)
            self.assertTrue(error)

    def test_default_evaluation_and_unicode_case(self):
        composition = {'version': 1, 'operations': [
            operation('source', selections=[
                selection('single', position={'direction': 'start', 'index': 2})],
                case='upper'),
        ]}
        self.assertEqual('CAFÉ', engine.evaluate_composition(
            'a-café', composition, {}))
        self.assertEqual('', engine.apply_case_conversion(None, 'upper'))
        self.assertEqual('42', engine.apply_case_conversion(42, None))

    def test_script_reexports_original_evaluator_names(self):
        path = os.path.join(COMMAND_DIR, 'script.py')
        with open(path, encoding='utf-8') as source:
            tree = ast.parse(source.read())
        imports = [node for node in tree.body
                   if isinstance(node, ast.ImportFrom)
                   and node.module == 'composition_engine']
        self.assertEqual(1, len(imports))
        namespace = {}
        module = ast.Module(body=imports, type_ignores=[])
        exec(compile(module, path, 'exec'), namespace)
        expected = (
            'DEFAULT_DELIMITERS', 'CANONICAL_DELIM', 'NAMED_DELIMS',
            'NUMERIC_REGEX', 'ALPHA_REGEX', 'MIXED_SUFFIX_NUM_REGEX',
            'SIGNED_NUMERIC_REGEX', 'SIGNED_SUFFIX_NUM_REGEX',
            'PROGRESSION_SOURCE_REGEX', 'build_tokenizer', 'tokenize',
            '_alpha_to_int', '_int_to_alpha', '_increment_value',
            'apply_case_conversion', '_resolve_progression_source',
            '_operation_progression_ref', '_sequence_source_refs',
            '_composition_uses_counter', 'build_counter_generator',
            '_resolve_source_window', '_resolve_source_selection',
            '_resolve_selected_tokens', '_resolve_tokenized_parameter',
            'evaluate_composition',
        )
        for name in expected:
            with self.subTest(name=name):
                self.assertIs(getattr(engine, name), namespace[name])

    def test_preview_item_uses_imported_engine_and_preserves_warnings(self):
        path = os.path.join(COMMAND_DIR, 'script.py')
        with open(path, encoding='utf-8') as source:
            tree = ast.parse(source.read())
        nodes = [node for node in tree.body
                 if (isinstance(node, ast.ImportFrom)
                     and node.module == 'composition_engine')
                 or (isinstance(node, ast.FunctionDef)
                     and node.name == 'replace_final_value')
                 or (isinstance(node, ast.ClassDef)
                     and node.name == 'PreviewItem')]
        namespace = {'validate_composition': validate_composition, 're': re}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), path, 'exec'),
             namespace)
        item = namespace['PreviewItem'](None, 'rm09-door')
        composition = {'version': 1, 'operations': [
            operation('source', selections=[
                selection('single', position={'direction': 'start', 'index': 1})],
                progression={'kind': 'seq', 'step': 1}),
        ]}
        item.format_value(composition, {}, engine.tokenize,
                          sequence_seeds={'val1': 'rm09'}, row_index=2,
                          find_text='rm', replace_text='room', final_case='upper')
        self.assertEqual('ROOM11', item.NewName)
        self.assertEqual('OK', item.tooltip)
        item.format_value(composition, {}, engine.tokenize, sequence_seeds={})
        self.assertEqual('rm09', item.NewName)
        self.assertEqual('Warning: val1: sequence seed is blank', item.tooltip)
        item.format_value(None, {}, engine.tokenize)
        self.assertEqual('', item.NewName)
        self.assertEqual('Composition Required', item.tooltip)


if __name__ == '__main__':
    unittest.main()
