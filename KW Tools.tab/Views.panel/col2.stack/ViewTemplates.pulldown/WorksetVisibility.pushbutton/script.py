import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')
clr.AddReference('System')
clr.AddReference('System.Xml')
clr.AddReference('PresentationFramework')
clr.AddReference('PresentationCore')
clr.AddReference('WindowsBase')

from Autodesk.Revit.DB import (
	BuiltInParameter,
	ElementId,
	FilteredElementCollector,
	FilteredWorksetCollector,
	View,
	WorksetKind,
	WorksetVisibility,
)
from System.IO import File, Path
from System.Windows.Markup import XamlReader
from System.Windows import (
	SystemParameters,
	WindowStartupLocation,
	Visibility,
)
from System.Windows.Controls import CheckBox
from System.Windows.Controls.Primitives import ToggleButton
from System.Windows.Media import (
	Brushes,
	SolidColorBrush,
	Color,
	VisualTreeHelper,
)
from System.Text.RegularExpressions import Regex
from System.ComponentModel import INotifyPropertyChanged, PropertyChangedEventArgs

from pyrevit import forms, revit, script


logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc

ALLOWED_TARGET_VIEW_TYPES = (
	'Area',
	'Ceiling',
	'Detail',
	'Elevation',
	'Engineering Plan',
	'Floor Plan',
	'Section',
	'ThreeD',
)


class SelectableViewItem(INotifyPropertyChanged):
	def __init__(self, element, item_type, view_type_name, selection_callback=None,
	             control_info=None):
		self.Element = element
		self.Name = element.Name
		self.ItemType = item_type
		self.ViewTypeName = view_type_name
		self.ControlInfo = control_info or ''
		self.HasControlInfo = bool(control_info)
		self._is_selected = False
		self._selection_callback = selection_callback
		self._changed_handlers = []

	def add_PropertyChanged(self, handler):
		self._changed_handlers.append(handler)

	def remove_PropertyChanged(self, handler):
		if handler in self._changed_handlers:
			self._changed_handlers.remove(handler)

	@property
	def IsSelected(self):
		return self._is_selected

	@IsSelected.setter
	def IsSelected(self, value):
		value = bool(value)
		if self._is_selected == value:
			return

		self._is_selected = value
		args = PropertyChangedEventArgs('IsSelected')
		for handler in list(self._changed_handlers):
			handler(self, args)
		if self._selection_callback:
			self._selection_callback(self, value)

	def ToString(self):
		return '[{0}] {1}'.format(self.ItemType, self.Name)


def _cfg_get(name):
	cfg = script.get_config()
	try:
		return getattr(cfg, name)
	except:
		return None


def _cfg_set(name, value):
	cfg = script.get_config()
	setattr(cfg, name, value)


def _is_rect_on_screen(left, top, width, height):
	try:
		v_left = float(SystemParameters.VirtualScreenLeft)
		v_top = float(SystemParameters.VirtualScreenTop)
		v_width = float(SystemParameters.VirtualScreenWidth)
		v_height = float(SystemParameters.VirtualScreenHeight)
	except:
		return True

	v_right = v_left + v_width
	v_bottom = v_top + v_height
	right = left + width
	bottom = top + height

	if right < v_left:
		return False
	if left > v_right:
		return False
	if bottom < v_top:
		return False
	if top > v_bottom:
		return False
	return True


def restore_window_position(window, key):
	left = _cfg_get(key + '_left')
	top = _cfg_get(key + '_top')
	if left is None or top is None:
		return

	try:
		left = float(left)
		top = float(top)
	except:
		return

	width = 800.0
	height = 600.0
	try:
		if window.Width > 0:
			width = float(window.Width)
		if window.Height > 0:
			height = float(window.Height)
	except:
		pass

	if _is_rect_on_screen(left, top, width, height):
		window.WindowStartupLocation = WindowStartupLocation.Manual
		window.Left = left
		window.Top = top


def save_window_position(window, key):
	try:
		_cfg_set(key + '_left', float(window.Left))
		_cfg_set(key + '_top', float(window.Top))
		script.save_config()
	except:
		pass


def load_xaml_window(xaml_name):
	script_dir = Path.GetDirectoryName(__file__)
	xaml_path = Path.Combine(script_dir, xaml_name)
	if not File.Exists(xaml_path):
		forms.alert('XAML not found: {0}'.format(xaml_path), exitscript=True)

	# pyRevit/IronPython does not provide compiled backing classes for x:Class,
	# so remove x:Class from loose XAML before parsing.
	xaml_text = File.ReadAllText(xaml_path)
	xaml_text = Regex.Replace(xaml_text, r'\s+x:Class="[^"]*"', '')
	return XamlReader.Parse(xaml_text)


def get_all_views_and_templates(document):
	views = []
	templates = []
	for view in FilteredElementCollector(document).OfClass(View):
		try:
			if view.IsTemplate:
				templates.append(view)
			elif not view.ViewType.ToString().startswith('Internal'):
				views.append(view)
		except:
			pass
	return views, templates


def get_template_control_info(views, templates):
	worksets_parameter = ElementId(BuiltInParameter.VIS_GRAPHICS_WORKSETS)
	controlling_templates = {}
	controlled_views = {}
	info_by_id = {}

	for template in templates:
		controlled_views[template.Id] = []
		if (worksets_parameter in template.GetTemplateParameterIds()
				and worksets_parameter not in template.GetNonControlledTemplateParameterIds()):
			controlling_templates[template.Id] = template

	for view in views:
		template = controlling_templates.get(view.ViewTemplateId)
		if template is not None:
			controlled_views[template.Id].append(view.Name)
			info_by_id[view.Id] = 'Workset visibility controlled by:\n{0}'.format(
				template.Name
			)

	for template in controlling_templates.values():
		names = sorted(controlled_views[template.Id], key=lambda name: name.lower())
		if names:
			info_by_id[template.Id] = 'Views with workset visibility controlled by this template:\n{0}'.format(
				'\n'.join(names)
			)
		else:
			info_by_id[template.Id] = (
				'No views have workset visibility controlled by this template.'
			)
	return info_by_id


def get_user_worksets(document):
	worksets = []
	for workset in (
		FilteredWorksetCollector(document)
		.OfKind(WorksetKind.UserWorkset)
		.ToWorksets()
	):
		if workset.Kind == WorksetKind.UserWorkset:
			worksets.append(workset)
	return sorted(worksets, key=lambda item: item.Name.lower())


def get_view_type_name(view):
	try:
		view_type_name = view.ViewType.ToString()
		view_type_labels = {
			'AreaPlan': 'Area',
			'CeilingPlan': 'Ceiling',
			'DraftingView': 'Detail',
			'Detail': 'Detail',
			'Elevation': 'Elevation',
			'EngineeringPlan': 'Engineering Plan',
			'FloorPlan': 'Floor Plan',
			'Section': 'Section',
			'ThreeD': 'ThreeD',
		}
		return view_type_labels.get(view_type_name, view_type_name)
	except:
		return 'Unknown'


def get_target_display_name(view):
	try:
		kind = 'View Template' if view.IsTemplate else 'View'
	except:
		kind = 'View'

	try:
		name = view.Name
	except:
		name = 'Unnamed'

	return '[{0}] {1}'.format(kind, name)


def get_target_name(view):
	try:
		return view.Name
	except:
		return 'Unnamed'


def get_workset_visibility_in_view(view, workset_id):
	try:
		return view.GetWorksetVisibility(workset_id)
	except Exception as ex:
		logger.debug(
			'Cannot read workset visibility in {0}: {1}'.format(
				get_target_display_name(view),
				ex,
			)
		)
		return None


def view_supports_workset_visibility(view, worksets):
	for workset in worksets:
		if get_workset_visibility_in_view(view, workset.Id) is not None:
			return True
	return False


def get_selected_target_views(document, document_ui, worksets):
	selected = []

	for element_id in document_ui.Selection.GetElementIds():
		element = document.GetElement(element_id)
		if not isinstance(element, View):
			continue
		if not view_supports_workset_visibility(element, worksets):
			continue
		selected.append(element)

	return selected


def get_uniform_visibility(target_views, workset_id):
	states = []
	for view in target_views:
		visibility = get_workset_visibility_in_view(view, workset_id)
		if visibility is None:
			return 'Unavailable'
		states.append(visibility)

	if not states:
		return None

	first_state = states[0]
	for state in states[1:]:
		if state != first_state:
			return None
	return first_state


def build_target_summary(target_views):
	if not target_views:
		return 'No targets selected.'

	return '\n'.join(get_target_display_name(view) for view in target_views)


class WorksetVisibilityItem(INotifyPropertyChanged):
	def __init__(
		self,
		workset,
		current_visibility,
		selection_callback=None,
	):
		self.Workset = workset
		self.Name = workset.Name
		self.CurrentStateText = self._format_state(current_visibility)
		self.RequestedVisibility = None
		self._selection_callback = selection_callback
		self._changed_handlers = []

	def _format_state(self, value):
		if value == 'Unavailable':
			return 'Unavailable'
		if value == WorksetVisibility.Visible:
			return 'On'
		if value == WorksetVisibility.Hidden:
			return 'Off'
		if value == WorksetVisibility.UseGlobalSetting:
			return 'Global'
		return 'Mixed'

	def add_PropertyChanged(self, handler):
		self._changed_handlers.append(handler)

	def remove_PropertyChanged(self, handler):
		if handler in self._changed_handlers:
			self._changed_handlers.remove(handler)

	def set_requested_visibility(self, value, notify_callback=True):
		if self.RequestedVisibility == value:
			return
		self.RequestedVisibility = value
		for name in ('IsOn', 'IsOff', 'IsGlobal'):
			args = PropertyChangedEventArgs(name)
			for handler in list(self._changed_handlers):
				handler(self, args)
		if notify_callback and self._selection_callback:
			self._selection_callback(self, value)

	def _set_button(self, visibility, checked):
		if checked:
			self.set_requested_visibility(visibility)
		elif self.RequestedVisibility == visibility:
			self.set_requested_visibility(None)

	@property
	def IsOn(self):
		return self.RequestedVisibility == WorksetVisibility.Visible

	@IsOn.setter
	def IsOn(self, value):
		self._set_button(WorksetVisibility.Visible, value)

	@property
	def IsOff(self):
		return self.RequestedVisibility == WorksetVisibility.Hidden

	@IsOff.setter
	def IsOff(self, value):
		self._set_button(WorksetVisibility.Hidden, value)

	@property
	def IsGlobal(self):
		return self.RequestedVisibility == WorksetVisibility.UseGlobalSetting

	@IsGlobal.setter
	def IsGlobal(self, value):
		self._set_button(WorksetVisibility.UseGlobalSetting, value)

	def ToString(self):
		return self.Name


class WorksetVisibilityDialog(object):
	def __init__(self, target_views, worksets):
		self.window = load_xaml_window('WorksetSelection.xaml')
		self.target_views = list(target_views) if target_views else []
		self.worksets = worksets

		self.page_title_text = self.window.FindName('PageTitleText')
		self.step1_panel = self.window.FindName('Step1Panel')
		self.step2_panel = self.window.FindName('Step2Panel')

		self.step1_nav_border = self.window.FindName('Step1NavBorder')
		self.step1_accent_border = self.window.FindName('Step1AccentBorder')
		self.step1_circle_border = self.window.FindName('Step1CircleBorder')
		self.step1_nav_text = self.window.FindName('Step1NavText')
		self.step1_state_text = self.window.FindName('Step1StateText')
		self.step2_nav_border = self.window.FindName('Step2NavBorder')
		self.step2_accent_border = self.window.FindName('Step2AccentBorder')
		self.step2_circle_border = self.window.FindName('Step2CircleBorder')
		self.step2_nav_text = self.window.FindName('Step2NavText')
		self.step2_state_text = self.window.FindName('Step2StateText')

		self.filter_combo = self.window.FindName('FilterCombo')
		self.view_type_filter_combo = self.window.FindName('ViewTypeFilterCombo')
		self.search_target_box = self.window.FindName('SearchTargetBox')
		self.selection_list = self.window.FindName('SelectionList')
		self.current_view_btn = self.window.FindName('CurrentViewBtn')
		self.selected_target_count_text = self.window.FindName('SelectedTargetCountText')
		self.target_summary_text = self.window.FindName('TargetSummaryText')
		self.search_box = self.window.FindName('SearchBox')
		self.workset_grid = self.window.FindName('WorksetGrid')
		self.set_all_on_btn = self.window.FindName('SetAllOnBtn')
		self.set_all_off_btn = self.window.FindName('SetAllOffBtn')
		self.set_all_global_btn = self.window.FindName('SetAllGlobalBtn')
		self.back_btn = self.window.FindName('BackBtn')
		self.cancel_btn = self.window.FindName('CancelBtn')
		self.next_btn = self.window.FindName('NextBtn')
		self.apply_btn = self.window.FindName('ApplyBtn')

		self.views, self.templates = get_all_views_and_templates(doc)
		self.template_control_info = get_template_control_info(self.views, self.templates)
		self.current_view = uidoc.ActiveView
		self.current_view_btn.IsEnabled = (
			self.current_view is not None
			and view_supports_workset_visibility(self.current_view, self.worksets)
		)
		if self.current_view_btn.IsEnabled:
			self.current_view_btn.ToolTip = self.current_view.Name
		else:
			self.current_view_btn.ToolTip = (
				'The current view does not support workset visibility.'
			)
		self.target_items = []
		self.filtered_target_items = []
		self.all_items = []
		self.filtered_items = []
		self.accepted = False
		self._updating_selection_checks = False
		self._pending_target_checkbox = None
		self._updating_visibility_buttons = False
		self._pending_workset_selection = None

		self._populate_view_type_filter()
		self._populate_target_items()
		self._populate_items()
		self.selection_list.ItemsSource = self.filtered_target_items
		self.workset_grid.ItemsSource = self.filtered_items

		self.filter_combo.SelectionChanged += self._on_filter_or_search_changed
		self.view_type_filter_combo.SelectionChanged += self._on_filter_or_search_changed
		self.search_target_box.TextChanged += self._on_filter_or_search_changed
		self.search_box.TextChanged += self._on_search_changed
		self.selection_list.SelectionChanged += self._on_target_selection_changed
		self.selection_list.PreviewMouseLeftButtonDown += (
			self._on_target_grid_preview_mouse_down
		)
		self.selection_list.PreviewMouseLeftButtonUp += (
			self._on_target_grid_preview_mouse_up
		)
		self.selection_list.PreviewKeyDown += self._on_target_grid_preview_key_down
		self.current_view_btn.Click += self._on_current_view_clicked
		self.workset_grid.PreviewMouseLeftButtonDown += (
			self._on_workset_grid_preview_mouse_down
		)
		self.workset_grid.PreviewKeyDown += self._on_workset_grid_preview_key_down
		self.set_all_on_btn.Click += self._on_set_all_on
		self.set_all_off_btn.Click += self._on_set_all_off
		self.set_all_global_btn.Click += self._on_set_all_global
		self.back_btn.Click += self._on_back
		self.cancel_btn.Click += self._on_cancel
		self.next_btn.Click += self._on_next
		self.apply_btn.Click += self._on_apply

		self.refresh_target_list()
		self.refresh_list()

		if self.target_views:
			self._show_step(2)
		else:
			self._show_step(1)

	def _populate_view_type_filter(self):
		self.view_type_filter_combo.Items.Clear()
		self.view_type_filter_combo.Items.Add('All Types')

		type_names = set()
		for view in self.views:
			view_type_name = get_view_type_name(view)
			if view_type_name in ALLOWED_TARGET_VIEW_TYPES:
				type_names.add(view_type_name)
		for template in self.templates:
			view_type_name = get_view_type_name(template)
			if view_type_name in ALLOWED_TARGET_VIEW_TYPES:
				type_names.add(view_type_name)

		for type_name in sorted(type_names, key=lambda item: item.lower()):
			self.view_type_filter_combo.Items.Add(type_name)

		self.view_type_filter_combo.SelectedIndex = 0

	def _on_filter_or_search_changed(self, sender, args):
		self.refresh_target_list()

	def _populate_target_items(self):
		for elements, item_type in ((self.views, 'View'), (self.templates, 'Template')):
			for element in elements:
				view_type_name = get_view_type_name(element)
				is_selected = any(element.Id == view.Id for view in self.target_views)
				if view_type_name not in ALLOWED_TARGET_VIEW_TYPES and not is_selected:
					continue
				item = SelectableViewItem(
					element, item_type, view_type_name,
					self._on_target_selection_check_changed,
					self.template_control_info.get(element.Id),
				)
				item._is_selected = is_selected
				self.target_items.append(item)

	def _on_current_view_clicked(self, sender, args):
		item = next(
			(item for item in self.target_items if item.Element.Id == self.current_view.Id),
			None,
		)
		if item is None:
			item = SelectableViewItem(
				self.current_view, 'View', get_view_type_name(self.current_view),
				self._on_target_selection_check_changed,
				self.template_control_info.get(self.current_view.Id),
			)
			self.target_items.append(item)

		self._updating_selection_checks = True
		try:
			item.IsSelected = True
		finally:
			self._updating_selection_checks = False

		if self.filter_combo.SelectedIndex == 2:
			self.filter_combo.SelectedIndex = 0
		if (
			self.view_type_filter_combo.SelectedItem is not None
			and self.view_type_filter_combo.SelectedItem not in ('All Types', item.ViewTypeName)
		):
			self.view_type_filter_combo.SelectedIndex = 0
		search_text = (self.search_target_box.Text or '').lower().strip()
		if search_text and search_text not in item.Name.lower():
			self.search_target_box.Text = ''
		self.refresh_target_list()
		self._updating_selection_checks = True
		try:
			self.selection_list.SelectedItems.Clear()
			self.selection_list.SelectedItems.Add(item)
		finally:
			self._updating_selection_checks = False
		self.selection_list.ScrollIntoView(item)

	def _on_target_selection_check_changed(self, item, is_selected):
		if getattr(self, '_updating_selection_checks', False):
			return

		selected_items = list(self.selection_list.SelectedItems)
		if item not in selected_items:
			selected_items = [item]

		self._updating_selection_checks = True
		try:
			for selected_item in selected_items:
				if getattr(selected_item, 'IsSelected', False) != is_selected:
					selected_item.IsSelected = is_selected
		finally:
			self._updating_selection_checks = False
		self._update_next_button()

	def _on_target_grid_preview_mouse_down(self, sender, args):
		self._pending_target_checkbox = None
		source = args.OriginalSource
		while source is not None and source != self.selection_list:
			if isinstance(source, CheckBox):
				self._pending_target_checkbox = source.DataContext
				return
			if isinstance(source, ToggleButton) and source.Tag == 'TemplateControlInfo':
				source.IsChecked = not source.IsChecked
				args.Handled = True
				return
			source = VisualTreeHelper.GetParent(source)

	def _on_target_grid_preview_mouse_up(self, sender, args):
		self._pending_target_checkbox = None

	def _on_target_grid_preview_key_down(self, sender, args):
		self._pending_target_checkbox = None

	def _on_target_selection_changed(self, sender, args):
		if getattr(self, '_updating_selection_checks', False):
			return

		self._updating_selection_checks = True
		try:
			for item in args.AddedItems:
				if item != getattr(self, '_pending_target_checkbox', None):
					item.IsSelected = True
		finally:
			self._updating_selection_checks = False
		self._update_next_button()

	def _selected_target_views(self):
		return [item.Element for item in self.target_items if item.IsSelected]

	def _update_next_button(self):
		selected = self._selected_target_views()
		self.next_btn.IsEnabled = bool(selected)
		self.selected_target_count_text.Text = (
			'{0} selected (including filtered targets)'.format(len(selected))
		)

	def refresh_target_list(self):
		self.filtered_target_items = []

		mode = self.filter_combo.SelectedIndex
		search_text = (self.search_target_box.Text or '').lower().strip()
		selected_view_type = self.view_type_filter_combo.SelectedItem
		if selected_view_type is None:
			selected_view_type = 'All Types'

		for item in self.target_items:
			if mode == 1 and item.ItemType != 'View':
				continue
			if mode == 2 and item.ItemType != 'Template':
				continue
			if search_text and search_text not in item.Name.lower():
				continue
			if selected_view_type != 'All Types' and item.ViewTypeName != selected_view_type:
				continue
			self.filtered_target_items.append(item)

		self._updating_selection_checks = True
		try:
			self.selection_list.ItemsSource = None
			self.selection_list.ItemsSource = self.filtered_target_items
			for item in self.filtered_target_items:
				if item.IsSelected:
					self.selection_list.SelectedItems.Add(item)
		finally:
			self._updating_selection_checks = False
		self._update_next_button()

	def _show_step(self, step):
		active_nav = SolidColorBrush(Color.FromRgb(45, 82, 110))
		muted_sidebar = SolidColorBrush(Color.FromRgb(190, 208, 220))
		muted_status = SolidColorBrush(Color.FromRgb(134, 174, 201))
		inactive_circle = SolidColorBrush(Color.FromRgb(73, 113, 143))
		active_circle = SolidColorBrush(Color.FromRgb(189, 84, 0))
		active_accent = active_circle

		if step == 1:
			self.step1_panel.Visibility = Visibility.Visible
			self.step2_panel.Visibility = Visibility.Collapsed
			self.page_title_text.Text = 'Select views and view templates'
			self.next_btn.Visibility = Visibility.Visible
			self.next_btn.IsDefault = True
			self._update_next_button()
			self.apply_btn.Visibility = Visibility.Collapsed
			self.apply_btn.IsDefault = False
			self.back_btn.Visibility = Visibility.Collapsed

			self.step1_nav_border.Background = active_nav
			self.step1_accent_border.Background = active_accent
			self.step1_accent_border.Visibility = Visibility.Visible
			self.step1_circle_border.Background = active_circle
			self.step1_nav_text.Foreground = Brushes.White
			self.step1_state_text.Text = 'In progress'
			self.step1_state_text.Foreground = muted_sidebar

			self.step2_nav_border.Background = Brushes.Transparent
			self.step2_accent_border.Visibility = Visibility.Collapsed
			self.step2_circle_border.Background = inactive_circle
			self.step2_nav_text.Foreground = muted_sidebar
			self.step2_state_text.Text = 'Configure'
			self.step2_state_text.Foreground = muted_status
		else:
			self.step1_panel.Visibility = Visibility.Collapsed
			self.step2_panel.Visibility = Visibility.Visible
			self.page_title_text.Text = 'Configure workset visibility'
			self.next_btn.Visibility = Visibility.Collapsed
			self.next_btn.IsDefault = False
			self.apply_btn.Visibility = Visibility.Visible
			self.apply_btn.IsDefault = True
			self.back_btn.Visibility = Visibility.Visible
			self.target_summary_text.Text = build_target_summary(self.target_views)

			self.step1_nav_border.Background = Brushes.Transparent
			self.step1_accent_border.Visibility = Visibility.Collapsed
			self.step1_circle_border.Background = inactive_circle
			self.step1_nav_text.Foreground = muted_sidebar
			self.step1_state_text.Text = 'Complete'
			self.step1_state_text.Foreground = muted_status

			self.step2_nav_border.Background = active_nav
			self.step2_accent_border.Background = active_accent
			self.step2_accent_border.Visibility = Visibility.Visible
			self.step2_circle_border.Background = active_circle
			self.step2_nav_text.Foreground = Brushes.White
			self.step2_state_text.Text = 'In progress'
			self.step2_state_text.Foreground = muted_sidebar

	def _on_next(self, sender, args):
		selected = self._selected_target_views()
		if not selected:
			forms.alert(
				'Please select at least one View or View Template '
				'that supports workset visibility.',
				title='Workset Visibility',
			)
			return

		unsupported = [
			view for view in selected
			if not view_supports_workset_visibility(view, self.worksets)
		]
		if unsupported:
			forms.alert(
				'These targets do not support workset visibility. '
				'Please unselect them:\n\n{0}'.format(
					'\n'.join(get_target_display_name(view) for view in unsupported)
				),
				title='Workset Visibility',
			)
			return

		self.target_views = selected
		self._populate_items()
		self.refresh_list()
		self._show_step(2)

	def _on_back(self, sender, args):
		self._show_step(1)

	def _populate_items(self):
		requested_by_workset = {}
		for item in self.all_items:
			requested_by_workset[str(item.Workset.Id)] = item.RequestedVisibility

		self.all_items = []
		for workset in self.worksets:
			current_visible = get_uniform_visibility(
				self.target_views,
				workset.Id,
			)
			item = WorksetVisibilityItem(
				workset,
				current_visible,
				self._on_workset_visibility_changed,
			)
			item.RequestedVisibility = requested_by_workset.get(
				str(workset.Id)
			)
			self.all_items.append(item)

	def _on_search_changed(self, sender, args):
		self.refresh_list()

	def refresh_list(self):
		search_text = (self.search_box.Text or '').lower().strip()
		self.filtered_items = [
			item
			for item in self.all_items
			if not search_text or search_text in item.Name.lower()
		]

		self.workset_grid.ItemsSource = None
		self.workset_grid.ItemsSource = self.filtered_items

	def _get_selected_rows(self):
		return list(self.workset_grid.SelectedItems)

	def _on_workset_grid_preview_mouse_down(self, sender, args):
		self._pending_workset_selection = None
		source = args.OriginalSource
		while source is not None and source != self.workset_grid:
			if isinstance(source, ToggleButton):
				self._pending_workset_selection = self._get_selected_rows()
				return
			source = VisualTreeHelper.GetParent(source)

	def _on_workset_grid_preview_key_down(self, sender, args):
		self._pending_workset_selection = None

	def _on_workset_visibility_changed(self, item, visibility):
		if getattr(self, '_updating_visibility_buttons', False):
			return

		for button in (
			self.set_all_on_btn,
			self.set_all_off_btn,
			self.set_all_global_btn,
		):
			button.IsChecked = False

		selected_items = getattr(
			self,
			'_pending_workset_selection',
			None,
		)
		self._pending_workset_selection = None
		if selected_items is None:
			selected_items = self._get_selected_rows()
		else:
			selected_items = list(selected_items)

		if item not in selected_items:
			selected_items = [item]

		self._updating_visibility_buttons = True
		try:
			for selected_item in selected_items:
				selected_item.set_requested_visibility(
					visibility,
					notify_callback=False,
				)
		finally:
			self._updating_visibility_buttons = False

	def _set_all_visibility(self, button, visibility):
		if not self.all_items:
			button.IsChecked = False
			forms.alert('Select one or more workset rows first.')
			return

		for other_button in (
			self.set_all_on_btn,
			self.set_all_off_btn,
			self.set_all_global_btn,
		):
			if other_button != button:
				other_button.IsChecked = False

		requested = visibility if button.IsChecked else None
		for item in self.all_items:
			item.set_requested_visibility(requested, notify_callback=False)

	def _on_set_all_on(self, sender, args):
		self._set_all_visibility(sender, WorksetVisibility.Visible)

	def _on_set_all_off(self, sender, args):
		self._set_all_visibility(sender, WorksetVisibility.Hidden)

	def _on_set_all_global(self, sender, args):
		self._set_all_visibility(sender, WorksetVisibility.UseGlobalSetting)

	def _on_cancel(self, sender, args):
		self.accepted = False
		self.window.DialogResult = False
		self.window.Close()

	def _on_apply(self, sender, args):
		for item in self.all_items:
			desired_visibility = item.RequestedVisibility
			if desired_visibility is None:
				continue

			for view in self.target_views:
				try:
					current_visibility = view.GetWorksetVisibility(item.Workset.Id)
				except Exception as ex:
					forms.alert(
						'Cannot read workset visibility in {0}:\n{1}'.format(
							get_target_display_name(view), ex
						),
						title='Workset Visibility',
					)
					return
				if current_visibility != desired_visibility:
					self.accepted = True
					self.window.DialogResult = True
					self.window.Close()
					return

		forms.alert('No workset visibility changes were requested.')

	def show(self):
		restore_window_position(self.window, 'workset_visibility_editor')
		result = self.window.ShowDialog()
		save_window_position(self.window, 'workset_visibility_editor')
		return bool(result)


def apply_workset_visibility(target_views, workset_items):
	updated_views = []
	updated_templates = []

	with revit.Transaction('Toggle Workset Visibility'):
		for view in target_views:
			view_changed = False

			for item in workset_items:
				desired_visibility = item.RequestedVisibility
				if desired_visibility is None:
					continue

				current_visibility = view.GetWorksetVisibility(item.Workset.Id)
				if current_visibility == desired_visibility:
					continue

				view.SetWorksetVisibility(item.Workset.Id, desired_visibility)
				view_changed = True

			if view_changed:
				if getattr(view, 'IsTemplate', False):
					updated_templates.append(get_target_name(view))
				else:
					updated_views.append(get_target_name(view))

	return updated_views, updated_templates


def print_visibility_summary(updated_views, updated_templates):
	if not updated_views and not updated_templates:
		print('No workset visibility changes were applied.')
		return

	if updated_views:
		print('Updated Views ({0}):'.format(len(updated_views)))
		for name in updated_views:
			print(' - {0}'.format(name))

	if updated_templates:
		print('Updated View Templates ({0}):'.format(len(updated_templates)))
		for name in updated_templates:
			print(' - {0}'.format(name))


def main():
	if not doc.IsWorkshared:
		forms.alert(
			'This command requires a workshared Revit model.',
			title='Workset Visibility',
		)
		return

	worksets = get_user_worksets(doc)
	if not worksets:
		forms.alert(
			'No user worksets were found in this document.',
			title='Workset Visibility',
		)
		return

	target_views = get_selected_target_views(doc, uidoc, worksets)
	visibility_dialog = WorksetVisibilityDialog(target_views, worksets)
	if not visibility_dialog.show() or not visibility_dialog.accepted:
		return

	try:
		updated_views, updated_templates = apply_workset_visibility(
			visibility_dialog.target_views,
			visibility_dialog.all_items,
		)
		print_visibility_summary(updated_views, updated_templates)
		forms.alert(
			'Workset visibility changes were applied.',
			title='Workset Visibility',
		)
	except Exception as ex:
		forms.alert(
			'Error applying workset visibility changes:\n{0}'.format(ex),
			title='Workset Visibility',
		)


if __name__ == '__main__':
	main()
