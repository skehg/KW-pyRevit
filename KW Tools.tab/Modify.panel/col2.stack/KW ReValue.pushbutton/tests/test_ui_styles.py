import os
import runpy
import sys
import tempfile
import types
import unittest
from unittest import mock


COMMAND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOADER_PATH = os.path.join(COMMAND_DIR, 'ui_styles.py')


class UIStylesTests(unittest.TestCase):
    def test_import_uses_assembly_name_and_loader_sets_file_base_uri(self):
        for assembly_name in ('System', 'System.Private.Uri'):
            with self.subTest(assembly_name=assembly_name):
                references = []
                calls = []

                class ParserContext(object):
                    BaseUri = None

                class XamlReader(object):
                    @staticmethod
                    def Parse(markup, context):
                        calls.append((markup, context.BaseUri))
                        return 'window'

                clr = types.ModuleType('clr')

                def add_reference(name):
                    if not isinstance(name, str):
                        raise TypeError('AddReference requires an assembly name')
                    references.append(name)

                clr.AddReference = add_reference
                assembly = types.SimpleNamespace(GetName=lambda: types.SimpleNamespace(
                    Name=assembly_name))
                property_info = types.SimpleNamespace(
                    PropertyType=types.SimpleNamespace(Assembly=assembly))
                clr.GetClrType = lambda cls: types.SimpleNamespace(
                    GetProperty=lambda name: property_info if name == 'BaseUri' else None)

                system = types.ModuleType('System')
                system.Uri = lambda path: ('uri', path)
                windows = types.ModuleType('System.Windows')
                markup_module = types.ModuleType('System.Windows.Markup')
                markup_module.ParserContext = ParserContext
                markup_module.XamlReader = XamlReader
                modules = {
                    'clr': clr,
                    'System': system,
                    'System.Windows': windows,
                    'System.Windows.Markup': markup_module,
                }
                with mock.patch.dict(sys.modules, modules):
                    loader = runpy.run_path(LOADER_PATH)
                    with tempfile.TemporaryDirectory() as directory:
                        path = os.path.join(directory, 'window.xaml')
                        with open(path, 'w', encoding='utf-8') as source:
                            source.write('<Window>café</Window>')
                        self.assertEqual('window', loader['load_window'](path))
                        self.assertEqual(
                            [('<Window>café</Window>', ('uri', os.path.abspath(path)))],
                            calls)
                self.assertEqual(['PresentationFramework', assembly_name], references)


if __name__ == '__main__':
    unittest.main()
