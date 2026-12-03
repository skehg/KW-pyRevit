import ast
import os
import unittest
import xml.etree.ElementTree as ET


SCRIPT = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'script.py')


class Visibility:
	Visible = 'visible'
	Hidden = 'hidden'
	UseGlobalSetting = 'global'


class PropertyChangedEventArgs:
	def __init__(self, name):
		self.PropertyName = name


class Transaction:
	def __enter__(self):
		return self

	def __exit__(self, exc_type, exc_value, traceback):
		return False


class Revit:
	def Transaction(self, name):
		return Transaction()


class Logger:
	def debug(self, message):
		pass


def load_subjects():
	with open(SCRIPT, 'r', encoding='utf-8') as source:
		tree = ast.parse(source.read(), filename=SCRIPT)
	names = {
		'WorksetVisibilityItem',
		'SelectableViewItem',
		'WorksetVisibilityDialog',
		'get_workset_visibility_in_view',
		'get_uniform_visibility',
		'get_target_name',
		'apply_workset_visibility',
		'get_template_control_info',
	}
	nodes = [node for node in tree.body if getattr(node, 'name', None) in names]
	module = ast.Module(body=nodes, type_ignores=[])
	scope = {
		'INotifyPropertyChanged': object,
		'PropertyChangedEventArgs': PropertyChangedEventArgs,
		'WorksetVisibility': Visibility,
		'revit': Revit(),
		'logger': Logger(),
		'get_target_display_name': lambda view: view.Name,
		'ToggleButton': type('ToggleButton', (object,), {}),
		'ElementId': lambda value: value,
		'BuiltInParameter': type('BuiltInParameter', (object,), {
			'VIS_GRAPHICS_WORKSETS': 'worksets',
		}),
	}
	exec(compile(module, SCRIPT, 'exec'), scope)
	return scope


class Workset:
	Id = 1
	Name = 'Architecture'


class View:
	def __init__(self, name, visibility, template=False):
		self.Name = name
		self.Id = name
		self.IsTemplate = template
		self.visibility = visibility
		self.writes = []

	def GetWorksetVisibility(self, workset_id):
		return self.visibility

	def SetWorksetVisibility(self, workset_id, visibility):
		self.visibility = visibility
		self.writes.append((workset_id, visibility))


def add_all_buttons(dialog):
	dialog.set_all_on_btn = type('Button', (object,), {'IsChecked': False})()
	dialog.set_all_off_btn = type('Button', (object,), {'IsChecked': False})()
	dialog.set_all_global_btn = type('Button', (object,), {'IsChecked': False})()


class WorksetVisibilityTests(unittest.TestCase):
	def setUp(self):
		self.subjects = load_subjects()
		self.item = self.subjects['WorksetVisibilityItem'](
			Workset(), Visibility.UseGlobalSetting
		)

	def test_stage1_item_tracks_tickbox_selection(self):
		SelectableViewItem = self.subjects['SelectableViewItem']
		element = type('Element', (object,), {'Name': 'View A'})()
		callback_values = []
		item = SelectableViewItem(
			element,
			'View',
			'Floor Plan',
			lambda selected_item, value: callback_values.append(value),
		)
		item.IsSelected = True
		self.assertTrue(item.IsSelected)
		self.assertEqual(callback_values, [True])

	def test_template_info_only_lists_views_with_controlled_worksets(self):
		class Template(object):
			def __init__(self, identity, name, applicable, excluded):
				self.Id = identity
				self.Name = name
				self.applicable = applicable
				self.excluded = excluded

			def GetTemplateParameterIds(self):
				return ['worksets'] if self.applicable else []

			def GetNonControlledTemplateParameterIds(self):
				return ['worksets'] if self.excluded else []

		def view(identity, name, template_id):
			return type('View', (object,), {
				'Id': identity, 'Name': name, 'ViewTemplateId': template_id,
			})()

		templates = [
			Template(1, 'Controls worksets', True, False),
			Template(2, 'Excluded worksets', True, True),
			Template(3, 'No workset setting', False, False),
			Template(4, 'Unused', True, False),
		]
		views = [
			view(10, 'Z view', 1),
			view(11, 'A view', 1),
			view(12, 'Excluded view', 2),
			view(13, 'Unsupported view', 3),
			view(14, 'No template', -1),
		]
		info = self.subjects['get_template_control_info'](views, templates)
		self.assertIn('Controls worksets', info[10])
		self.assertEqual(
			info[1],
			'Views with workset visibility controlled by this template:\nA view\nZ view',
		)
		self.assertTrue({12, 13, 14}.isdisjoint(info))
		self.assertTrue({2, 3}.isdisjoint(info))
		self.assertEqual(
			info[4],
			'No views have workset visibility controlled by this template.',
		)

	def test_info_icon_click_does_not_change_row_selection(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		dialog.selection_list = object()
		toggle_type = self.subjects['ToggleButton']
		toggle = toggle_type()
		toggle.Tag = 'TemplateControlInfo'
		toggle.IsChecked = False
		args = type('MouseArgs', (object,), {'OriginalSource': toggle, 'Handled': False})()
		scope = dialog._on_target_grid_preview_mouse_down.__func__.__globals__
		scope['CheckBox'] = type('CheckBox', (object,), {})

		dialog._on_target_grid_preview_mouse_down(None, args)
		self.assertTrue(args.Handled)
		self.assertTrue(toggle.IsChecked)
		self.assertIsNone(dialog._pending_target_checkbox)

	def test_name_column_info_icon_has_click_open_scrollable_details(self):
		xaml_path = os.path.join(
			os.path.dirname(os.path.dirname(__file__)),
			'WorksetSelection.xaml',
		)
		root = ET.parse(xaml_path).getroot()
		ns = {'wpf': 'http://schemas.microsoft.com/winfx/2006/xaml/presentation'}
		column = root.find(".//wpf:DataGridTemplateColumn[@Header='NAME']", ns)
		self.assertIsNotNone(column)
		self.assertEqual(column.get('SortMemberPath'), 'Name')
		icon = column.find(".//wpf:ToggleButton[@Tag='TemplateControlInfo']", ns)
		self.assertIsNotNone(icon)
		self.assertEqual(icon.get('Grid.Column'), '1')
		popup = column.find('.//wpf:Popup', ns)
		self.assertIn('IsChecked', popup.get('IsOpen'))
		self.assertEqual(popup.get('StaysOpen'), 'False')
		self.assertIsNotNone(popup.find('.//wpf:ScrollViewer', ns))
		details = popup.find('.//wpf:TextBlock', ns)
		self.assertEqual(details.get('Text'), '{Binding ControlInfo}')

	def test_stage1_tickbox_updates_all_selected_rows(self):
		SelectableViewItem = self.subjects['SelectableViewItem']
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		dialog = object.__new__(WorksetVisibilityDialog)
		dialog._updating_selection_checks = False
		dialog._update_next_button = lambda: None

		class SelectionList(object):
			SelectedItems = []

		dialog.selection_list = SelectionList()
		items = [
			SelectableViewItem(
				type('Element', (object,), {'Name': name})(),
				'View',
				'Floor Plan',
				dialog._on_target_selection_check_changed,
			)
			for name in ('View A', 'View B', 'View C')
		]
		dialog.selection_list.SelectedItems = [items[0], items[1]]
		items[0].IsSelected = True
		self.assertTrue(items[0].IsSelected)
		self.assertTrue(items[1].IsSelected)
		self.assertFalse(items[2].IsSelected)
		items[0].IsSelected = False
		self.assertFalse(items[0].IsSelected)
		self.assertFalse(items[1].IsSelected)

	def test_first_checkbox_click_is_not_undone_by_row_selection(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		dialog._updating_selection_checks = False
		dialog._update_next_button = lambda: None
		item_type = self.subjects['SelectableViewItem']
		item = item_type(
			type('Element', (object,), {'Name': 'View A'})(),
			'View', 'Floor Plan', dialog._on_target_selection_check_changed,
		)
		dialog.selection_list = type('Grid', (object,), {'SelectedItems': [item]})()
		checkbox_type = type('CheckBox', (object,), {})
		checkbox = checkbox_type()
		checkbox.DataContext = item
		scope = dialog._on_target_selection_changed.__func__.__globals__
		scope['CheckBox'] = checkbox_type
		scope['VisualTreeHelper'] = type(
			'VisualTreeHelper', (object,),
			{'GetParent': staticmethod(lambda source: None)},
		)
		mouse_args = type('MouseArgs', (object,), {'OriginalSource': checkbox})()
		selection_args = type('SelectionArgs', (object,), {'AddedItems': [item]})()

		dialog._on_target_grid_preview_mouse_down(None, mouse_args)
		dialog._on_target_selection_changed(None, selection_args)
		self.assertFalse(item.IsSelected)
		dialog._on_target_grid_preview_mouse_up(None, mouse_args)
		item.IsSelected = not item.IsSelected
		self.assertTrue(item.IsSelected)

		dialog._on_target_grid_preview_mouse_down(None, mouse_args)
		dialog._on_target_grid_preview_mouse_up(None, mouse_args)
		item.IsSelected = not item.IsSelected
		self.assertFalse(item.IsSelected)

		dialog._on_target_grid_preview_mouse_down(None, mouse_args)
		dialog._on_target_grid_preview_key_down(None, None)
		dialog._on_target_selection_changed(None, selection_args)
		self.assertTrue(item.IsSelected)

	def test_checkbox_click_keeps_multi_row_selection_behavior(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		dialog._updating_selection_checks = False
		dialog._update_next_button = lambda: None
		item_type = self.subjects['SelectableViewItem']
		items = [
			item_type(
				type('Element', (object,), {'Name': name})(),
				'View', 'Floor Plan', dialog._on_target_selection_check_changed,
			)
			for name in ('View A', 'View B')
		]
		dialog.selection_list = type('Grid', (object,), {'SelectedItems': items})()
		checkbox_type = type('CheckBox', (object,), {})
		checkbox = checkbox_type()
		checkbox.DataContext = items[0]
		child = type('Child', (object,), {'parent': checkbox})()
		scope = dialog._on_target_selection_changed.__func__.__globals__
		scope['CheckBox'] = checkbox_type
		scope['VisualTreeHelper'] = type(
			'VisualTreeHelper', (object,),
			{'GetParent': staticmethod(lambda source: source.parent)},
		)
		mouse_args = type('MouseArgs', (object,), {'OriginalSource': child})()
		selection_args = type('SelectionArgs', (object,), {'AddedItems': items})()
		dialog._on_target_grid_preview_mouse_down(None, mouse_args)
		dialog._on_target_selection_changed(None, selection_args)
		self.assertFalse(items[0].IsSelected)
		self.assertTrue(items[1].IsSelected)
		dialog._on_target_grid_preview_mouse_up(None, mouse_args)
		items[0].IsSelected = True
		self.assertTrue(all(item.IsSelected for item in items))

	def test_step1_next_button_tracks_target_selection(self):
		SelectableViewItem = self.subjects['SelectableViewItem']
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		dialog = object.__new__(WorksetVisibilityDialog)
		dialog.filtered_target_items = [
			SelectableViewItem(
				type('Element', (object,), {'Name': name})(),
				'View',
				'Floor Plan',
			)
			for name in ('View A', 'View B')
		]
		dialog.target_items = dialog.filtered_target_items
		dialog.current_view = None
		dialog.selected_target_count_text = type('Text', (object,), {'Text': ''})()
		dialog.selection_list = type(
			'Grid',
			(object,),
			{'SelectedItems': []},
		)()
		dialog.next_btn = type(
			'Button',
			(object,),
			{'IsEnabled': True},
		)()

		dialog._update_next_button()
		self.assertFalse(dialog.next_btn.IsEnabled)

		dialog.filtered_target_items[0].IsSelected = True
		dialog._update_next_button()
		self.assertTrue(dialog.next_btn.IsEnabled)

	def test_filtering_preserves_checked_views_and_explicit_unselection(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		item_type = self.subjects['SelectableViewItem']
		view_a = View('Alpha', Visibility.Visible)
		view_b = View('Beta', Visibility.Visible, True)
		dialog.target_items = [
			item_type(view_a, 'View', 'Floor Plan'),
			item_type(view_b, 'Template', 'Section'),
		]
		for item in dialog.target_items:
			item.IsSelected = True

		class SelectedItems(list):
			def Add(self, item):
				self.append(item)

			def Clear(self):
				del self[:]

		class Grid(object):
			def __init__(self):
				self.SelectedItems = SelectedItems()

			@property
			def ItemsSource(self):
				return self._source

			@ItemsSource.setter
			def ItemsSource(self, value):
				self._source = value
				self.SelectedItems[:] = []
				dialog._on_target_selection_changed(
					self, type('Args', (object,), {'AddedItems': []})()
				)

		dialog.selection_list = Grid()
		dialog.filter_combo = type('Combo', (object,), {'SelectedIndex': 1})()
		dialog.view_type_filter_combo = type('Combo', (object,), {'SelectedItem': 'Floor Plan'})()
		dialog.search_target_box = type('TextBox', (object,), {'Text': 'alpha'})()
		dialog.current_view = None
		dialog.next_btn = type('Button', (object,), {'IsEnabled': False})()
		dialog.selected_target_count_text = type('Text', (object,), {'Text': ''})()
		dialog.refresh_target_list()
		self.assertEqual(dialog.filtered_target_items, [dialog.target_items[0]])
		self.assertEqual(dialog._selected_target_views(), [view_a, view_b])
		self.assertTrue(dialog.next_btn.IsEnabled)
		self.assertIn('2 selected', dialog.selected_target_count_text.Text)

		dialog.target_items[0].IsSelected = False
		dialog.search_target_box.Text = ''
		dialog.filter_combo.SelectedIndex = 0
		dialog.view_type_filter_combo.SelectedItem = 'All Types'
		dialog.refresh_target_list()
		self.assertEqual(dialog._selected_target_views(), [view_b])
		self.assertEqual(dialog.selection_list.SelectedItems, [dialog.target_items[1]])

	def test_current_view_button_checks_and_reveals_without_losing_selection(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		view = View('Current', Visibility.Visible)
		other = View('Other', Visibility.Visible, True)
		item_type = self.subjects['SelectableViewItem']
		current_item = item_type(view, 'View', 'Floor Plan', dialog._on_target_selection_check_changed)
		other_item = item_type(other, 'Template', 'Section')
		other_item.IsSelected = True
		dialog.target_items = [current_item, other_item]
		dialog.current_view = view
		dialog._updating_selection_checks = False

		class SelectedItems(list):
			def Add(self, item):
				self.append(item)

			def Clear(self):
				del self[:]

		class Grid(object):
			def __init__(self):
				self.SelectedItems = SelectedItems()
				self.scrolled_to = None

			@property
			def ItemsSource(self):
				return self._source

			@ItemsSource.setter
			def ItemsSource(self, value):
				self._source = value
				self.SelectedItems[:] = []

			def ScrollIntoView(self, item):
				self.scrolled_to = item

		class Combo(object):
			def __init__(self, items, index):
				self.items = items
				self.SelectedIndex = index

			@property
			def SelectedItem(self):
				return self.items[self.SelectedIndex]

		dialog.selection_list = Grid()
		dialog.filter_combo = Combo(['Both', 'Views Only', 'Templates Only'], 2)
		dialog.view_type_filter_combo = Combo(['All Types', 'Section', 'Floor Plan'], 1)
		dialog.search_target_box = type('TextBox', (object,), {'Text': 'other'})()
		dialog.next_btn = type('Button', (object,), {'IsEnabled': False})()
		dialog.selected_target_count_text = type('Text', (object,), {'Text': ''})()

		dialog._on_current_view_clicked(None, None)
		self.assertTrue(dialog.next_btn.IsEnabled)
		self.assertEqual(dialog._selected_target_views(), [view, other])
		self.assertIn(current_item, dialog.filtered_target_items)
		self.assertEqual(dialog.selection_list.scrolled_to, current_item)
		self.assertEqual(dialog.filter_combo.SelectedIndex, 0)
		self.assertEqual(dialog.view_type_filter_combo.SelectedItem, 'All Types')
		self.assertEqual(dialog.search_target_box.Text, '')

		dialog._on_current_view_clicked(None, None)
		self.assertEqual(dialog._selected_target_views(), [view, other])
		current_item.IsSelected = False
		self.assertEqual(dialog._selected_target_views(), [other])

	def test_current_view_button_adds_missing_view_and_keeps_matching_filters(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		dialog.current_view = View('Current', Visibility.Visible)
		dialog.template_control_info = {dialog.current_view.Id: 'Controlled by template'}
		dialog.target_items = []
		dialog._updating_selection_checks = False
		dialog.filter_combo = type('Combo', (object,), {'SelectedIndex': 1})()
		dialog.view_type_filter_combo = type(
			'Combo', (object,), {'SelectedIndex': 1, 'SelectedItem': 'Floor Plan'}
		)()
		dialog.search_target_box = type('TextBox', (object,), {'Text': 'curr'})()
		dialog._on_current_view_clicked.__func__.__globals__['get_view_type_name'] = (
			lambda view: 'Floor Plan'
		)
		dialog.refresh_target_list = lambda: None
		scrolled = []
		class SelectedItems(list):
			def Add(self, item):
				self.append(item)

			def Clear(self):
				del self[:]

		dialog.selection_list = type(
			'Grid', (object,), {
				'SelectedItems': SelectedItems(),
				'ScrollIntoView': lambda self, item: scrolled.append(item),
			}
		)()

		dialog._on_current_view_clicked(None, None)
		self.assertEqual(dialog._selected_target_views(), [dialog.current_view])
		self.assertEqual(dialog.target_items[0].ControlInfo, 'Controlled by template')
		self.assertEqual(scrolled, dialog.target_items)
		self.assertEqual(dialog.filter_combo.SelectedIndex, 1)
		self.assertEqual(dialog.view_type_filter_combo.SelectedIndex, 1)
		self.assertEqual(dialog.search_target_box.Text, 'curr')

	def test_selecting_another_row_does_not_clear_a_checked_target(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		items = [
			self.subjects['SelectableViewItem'](
				View(name, Visibility.Visible), 'View', 'Floor Plan'
			)
			for name in ('A', 'B')
		]
		items[0].IsSelected = True
		dialog._updating_selection_checks = False
		dialog._update_next_button = lambda: None
		args = type('Args', (object,), {
			'AddedItems': [items[1]], 'RemovedItems': [items[0]],
		})()
		dialog._on_target_selection_changed(None, args)
		self.assertTrue(items[0].IsSelected)
		self.assertTrue(items[1].IsSelected)

	def test_next_uses_hidden_selections_and_reports_unsupported_targets(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		view_a = View('Visible', Visibility.Visible)
		view_b = View('Hidden', Visibility.Visible)
		dialog.target_items = [
			self.subjects['SelectableViewItem'](view, 'View', 'Floor Plan')
			for view in (view_a, view_b)
		]
		for item in dialog.target_items:
			item.IsSelected = True
		dialog.filtered_target_items = dialog.target_items[:1]
		dialog.current_view = None
		dialog.worksets = [Workset()]
		dialog.target_views = []
		dialog._populate_items = lambda: None
		dialog.refresh_list = lambda: None
		dialog._show_step = lambda step: None
		scope = dialog._on_next.__func__.__globals__
		scope['view_supports_workset_visibility'] = lambda view, worksets: view is view_a
		alerts = []
		scope['forms'] = type(
			'Forms', (object,),
			{'alert': staticmethod(lambda message, **kwargs: alerts.append(message))}
		)
		dialog._on_next(None, None)
		self.assertEqual(dialog.target_views, [])
		self.assertIn('Hidden', alerts[0])

		scope['view_supports_workset_visibility'] = lambda view, worksets: True
		dialog._on_next(None, None)
		self.assertEqual(dialog.target_views, [view_a, view_b])

	def test_all_buttons_toggle_and_are_mutually_exclusive(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		item_type = self.subjects['WorksetVisibilityItem']
		dialog.all_items = [item_type(Workset(), Visibility.Visible) for _ in range(2)]
		dialog.filtered_items = dialog.all_items[:1]
		dialog.set_all_on_btn = type('Button', (object,), {'IsChecked': False})()
		dialog.set_all_off_btn = type('Button', (object,), {'IsChecked': False})()
		dialog.set_all_global_btn = type('Button', (object,), {'IsChecked': False})()
		buttons = (
			(dialog.set_all_on_btn, dialog._on_set_all_on, Visibility.Visible),
			(dialog.set_all_off_btn, dialog._on_set_all_off, Visibility.Hidden),
			(dialog.set_all_global_btn, dialog._on_set_all_global, Visibility.UseGlobalSetting),
		)

		for button, handler, state in buttons:
			button.IsChecked = True
			handler(button, None)
			self.assertEqual(
				[other.IsChecked for other, _, _ in buttons],
				[other is button for other, _, _ in buttons],
			)
			self.assertEqual(
				[item.RequestedVisibility for item in dialog.all_items],
				[state, state],
			)

		dialog.all_items[0].set_requested_visibility(Visibility.Hidden)
		button, handler, _ = buttons[-1]
		button.IsChecked = False
		handler(button, None)
		self.assertFalse(any(other.IsChecked for other, _, _ in buttons))
		self.assertEqual(
			[item.RequestedVisibility for item in dialog.all_items], [None, None]
		)

		for button, handler, state in buttons:
			button.IsChecked = True
			handler(button, None)
			button.IsChecked = False
			handler(button, None)
			self.assertEqual(
				[item.RequestedVisibility for item in dialog.all_items], [None, None]
			)

	def test_all_button_does_not_stay_checked_with_no_worksets(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		dialog.all_items = []
		button = type('Button', (object,), {'IsChecked': True})()
		alerts = []
		dialog._set_all_visibility.__func__.__globals__['forms'] = type(
			'Forms', (object,),
			{'alert': staticmethod(lambda message: alerts.append(message))}
		)
		dialog._on_set_all_on(button, None)
		self.assertFalse(button.IsChecked)
		self.assertEqual(len(alerts), 1)

	def test_manual_row_changes_deactivate_all_without_clearing_requests(self):
		dialog = object.__new__(self.subjects['WorksetVisibilityDialog'])
		add_all_buttons(dialog)
		dialog._updating_visibility_buttons = False
		dialog._pending_workset_selection = None
		item_type = self.subjects['WorksetVisibilityItem']
		dialog.all_items = [
			item_type(Workset(), Visibility.Visible, dialog._on_workset_visibility_changed)
			for _ in range(2)
		]
		dialog.workset_grid = type('Grid', (object,), {'SelectedItems': []})()
		cases = (
			(dialog.set_all_on_btn, dialog._on_set_all_on, Visibility.Visible, 'IsOff'),
			(dialog.set_all_off_btn, dialog._on_set_all_off, Visibility.Hidden, 'IsGlobal'),
			(dialog.set_all_global_btn, dialog._on_set_all_global, Visibility.UseGlobalSetting, 'IsOn'),
		)
		for button, handler, state, manual_property in cases:
			button.IsChecked = True
			handler(button, None)
			setattr(dialog.all_items[0], manual_property, True)
			manual_state = dialog.all_items[0].RequestedVisibility
			self.assertNotEqual(manual_state, state)
			self.assertFalse(button.IsChecked)
			self.assertEqual(dialog.all_items[1].RequestedVisibility, state)

			button.IsChecked = True
			handler(button, None)
			self.assertEqual(
				[item.RequestedVisibility for item in dialog.all_items], [state, state]
			)
			button.IsChecked = False
			handler(button, None)
			self.assertEqual(
				[item.RequestedVisibility for item in dialog.all_items], [None, None]
			)

	def test_stage2_button_updates_all_selected_rows(self):
		WorksetVisibilityItem = self.subjects['WorksetVisibilityItem']
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		dialog = object.__new__(WorksetVisibilityDialog)
		add_all_buttons(dialog)
		dialog._updating_visibility_buttons = False
		dialog._pending_workset_selection = None

		items = [
			WorksetVisibilityItem(
				type('Workset', (object,), {'Id': index, 'Name': 'W{0}'.format(index)})(),
				Visibility.UseGlobalSetting,
				dialog._on_workset_visibility_changed,
			)
			for index in range(3)
		]

		class Grid(object):
			SelectedItems = items[:2]

		dialog.workset_grid = Grid()
		items[0].IsOff = True
		self.assertEqual(items[0].RequestedVisibility, Visibility.Hidden)
		self.assertEqual(items[1].RequestedVisibility, Visibility.Hidden)
		self.assertIsNone(items[2].RequestedVisibility)

		dialog._pending_workset_selection = items[:2]
		items[1].IsGlobal = True
		self.assertEqual(items[0].RequestedVisibility, Visibility.UseGlobalSetting)
		self.assertEqual(items[1].RequestedVisibility, Visibility.UseGlobalSetting)

	def test_stage2_only_propagates_when_clicked_row_was_already_selected(self):
		WorksetVisibilityItem = self.subjects['WorksetVisibilityItem']
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		dialog = object.__new__(WorksetVisibilityDialog)
		add_all_buttons(dialog)
		dialog._updating_visibility_buttons = False
		dialog._pending_workset_selection = []

		items = [
			WorksetVisibilityItem(
				type('Workset', (object,), {'Id': index, 'Name': 'W{0}'.format(index)})(),
				Visibility.UseGlobalSetting,
				dialog._on_workset_visibility_changed,
			)
			for index in range(2)
		]
		dialog._pending_workset_selection = [items[0]]
		dialog.workset_grid = type(
			'Grid',
			(object,),
			{'SelectedItems': [items[1]]},
		)()

		items[1].IsOn = True

		self.assertEqual(items[1].RequestedVisibility, Visibility.Visible)
		self.assertIsNone(items[0].RequestedVisibility)

	def test_keyboard_request_does_not_use_stale_mouse_selection(self):
		WorksetVisibilityItem = self.subjects['WorksetVisibilityItem']
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		dialog = object.__new__(WorksetVisibilityDialog)
		add_all_buttons(dialog)
		dialog._updating_visibility_buttons = False
		items = [
			WorksetVisibilityItem(
				type('Workset', (object,), {'Id': index, 'Name': 'W{0}'.format(index)})(),
				Visibility.UseGlobalSetting,
				dialog._on_workset_visibility_changed,
			)
			for index in range(3)
		]
		dialog._pending_workset_selection = items[:2]
		dialog.workset_grid = type(
			'Grid', (object,), {'SelectedItems': [items[0], items[2]]}
		)()

		dialog._on_workset_grid_preview_key_down(None, None)
		items[0].IsOn = True

		self.assertEqual(items[0].RequestedVisibility, Visibility.Visible)
		self.assertIsNone(items[1].RequestedVisibility)
		self.assertEqual(items[2].RequestedVisibility, Visibility.Visible)

	def test_clearing_active_request_updates_selected_rows_only(self):
		WorksetVisibilityItem = self.subjects['WorksetVisibilityItem']
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		dialog = object.__new__(WorksetVisibilityDialog)
		add_all_buttons(dialog)
		dialog._updating_visibility_buttons = False
		dialog._pending_workset_selection = None
		items = [
			WorksetVisibilityItem(
				type('Workset', (object,), {'Id': index, 'Name': 'W{0}'.format(index)})(),
				Visibility.UseGlobalSetting,
				dialog._on_workset_visibility_changed,
			)
			for index in range(3)
		]
		for item in items:
			item.set_requested_visibility(Visibility.Hidden, notify_callback=False)
		dialog.workset_grid = type(
			'Grid', (object,), {'SelectedItems': items[:2]}
		)()

		items[0].IsOff = False

		self.assertIsNone(items[0].RequestedVisibility)
		self.assertIsNone(items[1].RequestedVisibility)
		self.assertEqual(items[2].RequestedVisibility, Visibility.Hidden)

	def test_buttons_are_exclusive_and_can_be_cleared(self):
		item = self.item
		notifications = []
		item.add_PropertyChanged(
			lambda sender, args: notifications.append(args.PropertyName)
		)
		self.assertEqual(item.CurrentStateText, 'Global')
		self.assertIsNone(item.RequestedVisibility)
		item.IsOn = True
		self.assertEqual((item.IsOn, item.IsOff, item.IsGlobal), (True, False, False))
		item.IsGlobal = True
		self.assertEqual((item.IsOn, item.IsOff, item.IsGlobal), (False, False, True))
		item.IsOn = False
		self.assertEqual(item.RequestedVisibility, Visibility.UseGlobalSetting)
		item.IsGlobal = False
		self.assertIsNone(item.RequestedVisibility)
		item.IsOff = True
		self.assertEqual(item.RequestedVisibility, Visibility.Hidden)
		self.assertEqual(set(notifications), {'IsOn', 'IsOff', 'IsGlobal'})

	def test_refresh_preserves_requested_visibility_on_existing_items(self):
		item = self.item
		item.IsOff = True

		class TextBox(object):
			Text = ''

		class Grid(object):
			ItemsSource = None

		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		dialog = object.__new__(WorksetVisibilityDialog)
		dialog.search_box = TextBox()
		dialog.workset_grid = Grid()
		dialog.all_items = [item]

		dialog.refresh_list()

		self.assertEqual(dialog.filtered_items, [item])
		self.assertEqual(item.RequestedVisibility, Visibility.Hidden)

	def test_populate_preserves_requested_visibility_between_steps(self):
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		WorksetVisibilityItem = self.subjects['WorksetVisibilityItem']
		dialog = object.__new__(WorksetVisibilityDialog)
		dialog.worksets = [Workset()]
		dialog.target_views = []
		dialog.all_items = [
			WorksetVisibilityItem(Workset(), Visibility.UseGlobalSetting)
		]
		dialog.all_items[0].IsOff = True
		dialog._on_workset_visibility_changed = (
			lambda item, visibility: None
		)

		original_item = dialog.all_items[0]
		dialog._populate_items()

		self.assertIsNot(dialog.all_items[0], original_item)
		self.assertEqual(
			dialog.all_items[0].RequestedVisibility,
			Visibility.Hidden,
		)

	def test_back_restores_preselected_targets_for_return_to_step2(self):
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		WorksetVisibilityItem = self.subjects['WorksetVisibilityItem']
		SelectableViewItem = self.subjects['SelectableViewItem']
		dialog = object.__new__(WorksetVisibilityDialog)
		view = View('A', Visibility.UseGlobalSetting)
		view_item = SelectableViewItem(view, 'View', 'Floor Plan')

		class SelectedItems(list):
			def Add(self, item):
				self.append(item)

		dialog.target_views = [view]
		view_item.IsSelected = True
		dialog.target_items = [view_item]
		dialog.current_view = None
		dialog.filtered_target_items = [view_item]
		dialog.selection_list = type(
			'Grid', (object,), {'SelectedItems': SelectedItems()}
		)()
		dialog.worksets = [Workset()]
		dialog.all_items = [WorksetVisibilityItem(Workset(), Visibility.Visible)]
		dialog.all_items[0].IsOff = True
		dialog._show_step = lambda step: None
		dialog.refresh_list = lambda: None
		dialog._on_workset_visibility_changed = lambda item, visibility: None
		scope = dialog._on_next.__func__.__globals__
		scope['view_supports_workset_visibility'] = lambda element, worksets: True
		alerts = []
		scope['forms'] = type(
			'Forms', (object,), {'alert': staticmethod(lambda *args, **kwargs: alerts.append(args))}
		)

		dialog._on_back(None, None)
		dialog._on_next(None, None)

		self.assertEqual(alerts, [])
		self.assertEqual(dialog.target_views, [view])
		self.assertEqual(dialog.all_items[0].RequestedVisibility, Visibility.Hidden)

	def test_returning_to_step2_keeps_requests_and_refreshes_current_state(self):
		WorksetVisibilityDialog = self.subjects['WorksetVisibilityDialog']
		WorksetVisibilityItem = self.subjects['WorksetVisibilityItem']
		SelectableViewItem = self.subjects['SelectableViewItem']
		dialog = object.__new__(WorksetVisibilityDialog)
		view_a = View('A', Visibility.Visible)
		view_b = View('B', Visibility.UseGlobalSetting)
		items = [
			SelectableViewItem(view, 'View', 'Floor Plan')
			for view in (view_a, view_b)
		]

		class SelectedItems(list):
			def Add(self, item):
				self.append(item)

		dialog.target_views = [view_a]
		items[0].IsSelected = True
		dialog.target_items = items
		dialog.current_view = None
		dialog.filtered_target_items = items
		dialog.selection_list = type(
			'Grid', (object,), {'SelectedItems': SelectedItems([items[0]])}
		)()
		dialog.worksets = [
			type('Workset', (object,), {'Id': index, 'Name': 'W{0}'.format(index)})()
			for index in range(2)
		]
		dialog.all_items = [
			WorksetVisibilityItem(workset, Visibility.Visible)
			for workset in dialog.worksets
		]
		dialog.all_items[0].IsOff = True
		dialog.all_items[1].IsGlobal = True
		dialog._show_step = lambda step: None
		dialog.refresh_list = lambda: None
		dialog._on_workset_visibility_changed = lambda item, visibility: None
		dialog._on_next.__func__.__globals__['view_supports_workset_visibility'] = (
			lambda element, worksets: True
		)

		dialog._on_back(None, None)
		dialog.selection_list.SelectedItems[:] = [items[1]]
		items[0].IsSelected = False
		items[1].IsSelected = True
		dialog._on_next(None, None)

		self.assertEqual(dialog.target_views, [view_b])
		self.assertEqual(
			[item.RequestedVisibility for item in dialog.all_items],
			[Visibility.Hidden, Visibility.UseGlobalSetting],
		)
		self.assertEqual(
			[item.CurrentStateText for item in dialog.all_items],
			['Global', 'Global'],
		)

	def test_current_state_compares_overrides_not_effective_visibility(self):
		views = [View('A', Visibility.Visible), View('B', Visibility.UseGlobalSetting)]
		get_uniform = self.subjects['get_uniform_visibility']
		self.assertIsNone(get_uniform(views, 1))
		views[0].visibility = Visibility.UseGlobalSetting
		self.assertEqual(get_uniform(views, 1), Visibility.UseGlobalSetting)

	def test_current_state_is_unavailable_if_a_view_cannot_be_read(self):
		class BrokenView(View):
			def GetWorksetVisibility(self, workset_id):
				raise ValueError('read failed')

		views = [View('A', Visibility.Visible), BrokenView('B', Visibility.Visible)]
		state = self.subjects['get_uniform_visibility'](views, 1)
		item = self.subjects['WorksetVisibilityItem'](Workset(), state)
		self.assertEqual(item.CurrentStateText, 'Unavailable')

	def test_apply_preserves_unchanged_and_sets_explicit_global_or_on(self):
		views = [View('A', Visibility.UseGlobalSetting), View('B', Visibility.Visible, True)]
		apply_visibility = self.subjects['apply_workset_visibility']
		self.assertEqual(apply_visibility(views, [self.item]), ([], []))
		self.item.IsOn = True
		self.assertEqual(apply_visibility(views, [self.item]), (['A'], []))
		self.assertEqual(views[0].writes, [(1, Visibility.Visible)])
		self.item.IsGlobal = True
		self.assertEqual(apply_visibility(views, [self.item]), (['A'], ['B']))
		self.assertEqual(views[1].writes, [(1, Visibility.UseGlobalSetting)])

	def test_apply_surfaces_read_errors(self):
		class BrokenView(View):
			def GetWorksetVisibility(self, workset_id):
				raise ValueError('read failed')

		self.item.IsOn = True
		with self.assertRaisesRegex(ValueError, 'read failed'):
			self.subjects['apply_workset_visibility'](
				[BrokenView('A', Visibility.Hidden)], [self.item]
			)

	def test_unified_xaml_contains_the_sidebar_and_both_workflow_steps(self):
		xaml_path = os.path.join(
			os.path.dirname(os.path.dirname(__file__)),
			'WorksetSelection.xaml',
		)
		root = ET.parse(xaml_path).getroot()
		names = set()
		checkbox_bound = False
		current_view_button = False
		grid_text_styles = False
		rounded_primary_button = False
		for element in root.iter():
			name = element.attrib.get('{http://schemas.microsoft.com/winfx/2006/xaml}Name')
			if name:
				names.add(name)
			if name == 'CurrentViewBtn' and element.tag.endswith('Button'):
				current_view_button = True
			if element.tag.endswith('CheckBox'):
				if 'IsSelected' in str(element.attrib):
					checkbox_bound = True
			if element.attrib.get(
				'{http://schemas.microsoft.com/winfx/2006/xaml}Key'
			) == 'GridTextStyle':
				grid_text_styles = True
			if element.tag.endswith('Style') and element.attrib.get(
				'{http://schemas.microsoft.com/winfx/2006/xaml}Key'
			) == 'PrimaryButtonStyle':
				rounded_primary_button = 'CornerRadius' in ET.tostring(
					element, encoding='unicode'
				)

		required_names = {
			'Step1NavBorder',
			'Step2NavBorder',
			'Step1Panel',
			'Step2Panel',
			'SelectionList',
			'WorksetGrid',
			'NextBtn',
			'ApplyBtn',
		}
		self.assertTrue(required_names.issubset(names))
		self.assertTrue(checkbox_bound)
		self.assertTrue(current_view_button)
		self.assertTrue(grid_text_styles)
		self.assertTrue(rounded_primary_button)

	def test_script_no_longer_opens_a_separate_target_dialog(self):
		with open(SCRIPT, 'r', encoding='utf-8') as source:
			text = source.read()
		self.assertNotIn('SelectViewTemplateDialog', text)
		self.assertIn('visibility_dialog.target_views', text)

	def test_current_view_is_between_search_and_filters(self):
		xaml_path = os.path.join(
			os.path.dirname(os.path.dirname(__file__)),
			'WorksetSelection.xaml',
		)
		root = ET.parse(xaml_path).getroot()
		name_attr = '{http://schemas.microsoft.com/winfx/2006/xaml}Name'
		controls = {}
		for element in root.iter():
			name = element.attrib.get(name_attr)
			if name in ('SearchTargetBox', 'CurrentViewBtn', 'FilterCombo', 'ViewTypeFilterCombo'):
				controls[name] = element
		parents = {child: parent for parent in root.iter() for child in parent}
		search = controls['SearchTargetBox']
		current = controls['CurrentViewBtn']
		filter_panel = parents[controls['FilterCombo']]
		type_panel = parents[controls['ViewTypeFilterCombo']]
		self.assertIs(parents[search], parents[current])
		self.assertIs(parents[search], parents[filter_panel])
		self.assertIs(parents[search], parents[type_panel])
		self.assertEqual(
			[element.attrib['Grid.Column'] for element in (search, current, filter_panel, type_panel)],
			['0', '1', '2', '3'],
		)

	def test_active_stage_and_penpot_control_styles_are_preserved(self):
		with open(SCRIPT, 'r', encoding='utf-8') as source:
			script_text = source.read()
		self.assertIn(
			'SolidColorBrush(Color.FromRgb(189, 84, 0))',
			script_text,
		)
		self.assertIn('self.step1_accent_border.Background = active_accent', script_text)
		self.assertIn('self.step2_accent_border.Background = active_accent', script_text)

	def test_stage2_disables_row_virtualization_and_uses_row_buttons(self):
		xaml_path = os.path.join(
			os.path.dirname(os.path.dirname(__file__)),
			'WorksetSelection.xaml',
		)
		root = ET.parse(xaml_path).getroot()
		xaml_ns = '{http://schemas.microsoft.com/winfx/2006/xaml}'
		virtualization_attributes = {
			'VirtualizingPanel.IsVirtualizing': 'False',
			'EnableRowVirtualization': 'False',
			'EnableColumnVirtualization': 'False',
			'ScrollViewer.CanContentScroll': 'False',
		}

		grid = None
		names = set()
		all_button_contents = {}
		for element in root.iter():
			name = element.attrib.get(xaml_ns + 'Name')
			if name:
				names.add(name)
			if name == 'WorksetGrid':
				grid = element
			if name in {'SetAllOnBtn', 'SetAllOffBtn', 'SetAllGlobalBtn'}:
				all_button_contents[name] = element.attrib.get('Content')
				self.assertTrue(element.tag.endswith('ToggleButton'))
				self.assertEqual(element.attrib.get('Style'), '{StaticResource VisibilityToggleStyle}')

		self.assertIsNotNone(grid)
		for attribute, expected in virtualization_attributes.items():
			self.assertEqual(grid.attrib.get(attribute), expected)
		self.assertTrue(
			{'SetSelectedOnBtn', 'SetSelectedOffBtn', 'SetSelectedGlobalBtn'}
			.isdisjoint(names)
		)
		self.assertEqual(
			all_button_contents,
			{
				'SetAllOnBtn': 'On all',
				'SetAllOffBtn': 'Off all',
				'SetAllGlobalBtn': 'Global all',
			},
		)

	def test_request_buttons_update_their_source_immediately(self):
		xaml_path = os.path.join(
			os.path.dirname(os.path.dirname(__file__)),
			'WorksetSelection.xaml',
		)
		root = ET.parse(xaml_path).getroot()
		bindings = {
			element.attrib['Content']: element.attrib.get('IsChecked')
			for element in root.iter()
			if element.tag.endswith('ToggleButton')
			and element.attrib.get('Content') in ('On', 'Off', 'Global')
		}
		self.assertEqual(set(bindings), {'On', 'Off', 'Global'})
		for binding in bindings.values():
			self.assertIn('Mode=TwoWay', binding)
			self.assertIn('UpdateSourceTrigger=PropertyChanged', binding)

	def test_bulk_buttons_share_requested_column_geometry(self):
		xaml_path = os.path.join(
			os.path.dirname(os.path.dirname(__file__)),
			'WorksetSelection.xaml',
		)
		root = ET.parse(xaml_path).getroot()
		ns = {'wpf': 'http://schemas.microsoft.com/winfx/2006/xaml/presentation'}
		name_key = '{http://schemas.microsoft.com/winfx/2006/xaml}Name'
		bulk = {
			element.get(name_key): element
			for element in root.findall('.//wpf:ToggleButton', ns)
			if element.get(name_key) in ('SetAllOnBtn', 'SetAllOffBtn', 'SetAllGlobalBtn')
		}
		column = root.find(".//wpf:DataGridTemplateColumn[@Header='REQUESTED CHANGE']", ns)
		row_buttons = {
			element.get('Content'): element
			for element in column.findall('.//wpf:ToggleButton', ns)
		}
		for bulk_name, row_name in (
			('SetAllOnBtn', 'On'), ('SetAllOffBtn', 'Off'), ('SetAllGlobalBtn', 'Global')
		):
			for property_name in ('Width', 'Margin'):
				self.assertEqual(
					bulk[bulk_name].get(property_name),
					row_buttons[row_name].get(property_name),
				)
		toolbar = next(
			grid for grid in root.findall('.//wpf:Grid', ns)
			if grid.find(".//wpf:ToggleButton[@Content='On all']", ns) is not None
			and len(grid.findall('./wpf:Grid.ColumnDefinitions/wpf:ColumnDefinition', ns)) == 4
		)
		definitions = toolbar.findall('./wpf:Grid.ColumnDefinitions/wpf:ColumnDefinition', ns)
		for index in range(3):
			self.assertEqual(
				definitions[index].get('Width'),
				'{Binding ElementName=WorksetGrid, Path=Columns[%d].ActualWidth}' % index,
			)

	def test_selection_and_requested_change_styles_match_design(self):
		xaml_path = os.path.join(
			os.path.dirname(os.path.dirname(__file__)),
			'WorksetSelection.xaml',
		)
		root = ET.parse(xaml_path).getroot()
		ns = {'wpf': 'http://schemas.microsoft.com/winfx/2006/xaml/presentation'}
		key = '{http://schemas.microsoft.com/winfx/2006/xaml}Key'
		brushes = {
			brush.get(key): brush.get('Color')
			for brush in root.findall('.//wpf:SolidColorBrush', ns)
		}
		self.assertEqual(brushes['SelectedRowBrush'], '#E8F3FA')
		self.assertEqual(brushes['ReviewBrush'], '#FFF4DC')
		self.assertEqual(brushes['ReviewTextBrush'], '#906018')

		styles = root.findall('.//wpf:Style', ns)
		cell_style = next(style for style in styles if style.get('TargetType') == 'DataGridCell')
		selected = cell_style.find(
			"./wpf:Style.Triggers/wpf:Trigger[@Property='IsSelected'][@Value='True']", ns
		)
		self.assertIsNotNone(selected)
		selected_setters = {setter.get('Property'): setter.get('Value') for setter in selected}
		self.assertEqual(selected_setters['Background'], '{StaticResource SelectedRowBrush}')
		self.assertEqual(selected_setters['Foreground'], '{StaticResource NavyBrush}')

		toggle_style = next(style for style in styles if style.get(key) == 'VisibilityToggleStyle')
		checked = toggle_style.find(
			".//wpf:Trigger[@Property='IsChecked'][@Value='True']", ns
		)
		self.assertIsNotNone(checked)
		checked_setters = {setter.get('Property'): setter.get('Value') for setter in checked}
		self.assertEqual(checked_setters['Background'], '{StaticResource ReviewBrush}')
		self.assertEqual(checked_setters['Foreground'], '{StaticResource ReviewTextBrush}')
		self.assertEqual(checked_setters['FontSize'], '11')
		self.assertEqual(checked_setters['FontWeight'], 'Bold')


if __name__ == '__main__':
	unittest.main()
