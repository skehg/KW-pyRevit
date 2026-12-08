# -*- coding: utf-8 -*-
"""Pure tokenization and composition evaluator for KW ReValue."""
import re
from rule_model import validate_composition

try:
    string_types = (basestring,)
except NameError:
    string_types = (str,)

# ============================================================================
# DEFAULT TOKENIZATION CONFIG
# ============================================================================

DEFAULT_DELIMITERS = r'-_/,\|'
CANONICAL_DELIM = '|'

# Named delimiters for user-friendly syntax
NAMED_DELIMS = {
    'space': ' ',
    'hyphen': '-',
    'underscore': '_',
}


def build_tokenizer(delimiters):
    """Build a tokenizer function with the given delimiters."""
    try:
        # Escape delimiters for regex
        escaped = ''.join(['\\' + c if c in r'-[]{}()*+?.^\\|' else c for c in delimiters])
        delim_regex = re.compile(r'[%s]+' % escaped)
    except:
        # Fallback to default if regex fails
        delim_regex = re.compile(r'[%s]+' % DEFAULT_DELIMITERS)
    
    def tokenize(input_text):
        """Normalize and split input_text into tokens."""
        if not input_text:
            return []
        
        normalized = delim_regex.sub(CANONICAL_DELIM, input_text)
        raw_tokens = normalized.split(CANONICAL_DELIM)
        tokens = [t.strip() for t in raw_tokens if t.strip()]
        return tokens
    
    return tokenize


# Default tokenizer
tokenize = build_tokenizer(DEFAULT_DELIMITERS)

NUMERIC_REGEX = re.compile(r'^\d+$')
ALPHA_REGEX = re.compile(r'^[A-Za-z]+$')
MIXED_SUFFIX_NUM_REGEX = re.compile(r'^(.*?)(\d+)$')


def _alpha_to_int(text):
    """Convert alpha sequence (A..Z, AA..) to 1-based integer."""
    total = 0
    for ch in text.upper():
        total = (total * 26) + (ord(ch) - ord('A') + 1)
    return total


def _int_to_alpha(num):
    """Convert 1-based integer to alpha sequence (A..Z, AA..)."""
    if num < 1:
        return ''

    chars = []
    while num > 0:
        num, rem = divmod(num - 1, 26)
        chars.append(chr(ord('A') + rem))
    chars.reverse()
    return ''.join(chars)


SIGNED_NUMERIC_REGEX = re.compile(r'^-?\d+$')
SIGNED_SUFFIX_NUM_REGEX = re.compile(r'^(.*?)(-?\d+)$')
PROGRESSION_SOURCE_REGEX = re.compile(r'^(val[1-9]\d*|param[1-5])$', re.IGNORECASE)


def _increment_value(value, increment):
    """Advance a numeric, alphabetic, or prefix-plus-number value."""
    original = '' if value is None else str(value)
    text = original.strip()
    if not text:
        return original, 'source value is blank'

    if SIGNED_NUMERIC_REGEX.match(text):
        number = int(text) + increment
        sign = '-' if number < 0 else ''
        return '{}{}'.format(sign, str(abs(number)).zfill(len(text.lstrip('-')))), None

    if ALPHA_REGEX.match(text):
        number = _alpha_to_int(text) + increment
        if number < 1:
            return original, 'alphabetic value would move below A'
        alpha = _int_to_alpha(number)
        if text.islower():
            alpha = alpha.lower()
        return alpha, None

    match = SIGNED_SUFFIX_NUM_REGEX.match(text)
    if match and match.group(1):
        prefix = match.group(1)
        suffix = match.group(2)
        number = int(suffix) + increment
        sign = '-' if number < 0 else ''
        return '{}{}{}'.format(
            prefix, sign, str(abs(number)).zfill(len(suffix.lstrip('-')))), None

    return original, 'source value is not numeric, alphabetic, or prefix-plus-number'


def apply_case_conversion(value, case_name):
    """Convert text to the requested case, leaving it unchanged for None."""
    if value is None:
        text = ''
    elif isinstance(value, string_types):
        text = value
    else:
        text = str(value)
    if not case_name or case_name == 'None':
        return text
    case_key = str(case_name).strip().lower()
    if case_key == 'upper':
        return text.upper()
    if case_key == 'lower':
        return text.lower()
    if case_key == 'title':
        return text.title()
    if case_key == 'sentence':
        return text[:1].upper() + text[1:].lower()
    return text


def _resolve_progression_source(source_ref, tokens, param_dict, composition=None):
    """Get one token or selected parameter value for an inc/seq operation."""
    if source_ref.startswith('val'):
        try:
            token_index = int(source_ref[3:]) - 1
            if token_index >= 0 and token_index < len(tokens):
                return tokens[token_index]
        except Exception:
            pass
        return ''

    if source_ref.startswith('ptoken') and composition is not None:
        try:
            operation_index = int(source_ref[6:])
            item = composition['operations'][operation_index]
            if item.get('kind') == 'parameter' and item.get('tokenize'):
                return _resolve_tokenized_parameter(
                    item, param_dict.get(item.get('parameter'), ''))
        except Exception:
            pass
        return ''

    return param_dict.get(source_ref, '')


def _operation_progression_ref(operation_index, item):
    if item['kind'] == 'source':
        selections = item['selections']
        if len(selections) == 1 and selections[0].get('kind') == 'single':
            position = selections[0].get('position', {})
            if position.get('direction') == 'start':
                return 'val{}'.format(position['index'])
    elif item['kind'] == 'parameter':
        if item.get('tokenize'):
            return 'ptoken{}'.format(operation_index)
        return item['parameter']
    elif item['kind'] == 'original':
        return 'orig'
    return ''


def _sequence_source_refs(composition):
    """Return source references used by sequence operations."""
    source_refs = []
    validate_composition(composition)
    for operation_index, item in enumerate(composition['operations']):
        progression = item.get('progression')
        if not progression or progression['kind'] != 'seq':
            continue
        ref = _operation_progression_ref(operation_index, item)
        if not ref:
            continue
        if ref not in source_refs:
            source_refs.append(ref)
    return source_refs


def _composition_uses_counter(composition):
    if isinstance(composition, dict) and composition.get('operations') == []:
        return False
    validate_composition(composition)
    return any(item['kind'] == 'counter' for item in composition['operations'])


def build_counter_generator(start_text, increment_text):
    """Build counter generator supporting numeric, alpha, and prefix+numeric."""
    start_text = '' if start_text is None else str(start_text).strip()
    increment_text = '' if increment_text is None else str(increment_text).strip()

    if not start_text:
        return None, 'Counter Start value is required when the composition uses Counter.'

    if not increment_text:
        increment_text = '1'

    try:
        increment = int(increment_text)
    except Exception:
        return None, 'Increment value must be an integer.'

    if increment < 0:
        return None, 'Increment value must be 0 or greater.'

    if NUMERIC_REGEX.match(start_text):
        width = len(start_text)
        base = int(start_text)

        def _numeric_counter(index):
            value = base + (index * increment)
            return str(value).zfill(width)

        return _numeric_counter, None

    if ALPHA_REGEX.match(start_text):
        base = _alpha_to_int(start_text)
        is_lower = start_text.islower()

        def _alpha_counter(index):
            value = base + (index * increment)
            alpha = _int_to_alpha(value)
            if is_lower:
                return alpha.lower()
            return alpha

        return _alpha_counter, None

    match = MIXED_SUFFIX_NUM_REGEX.match(start_text)
    if match and match.group(1):
        prefix = match.group(1)
        suffix = match.group(2)
        width = len(suffix)
        base = int(suffix)

        def _mixed_counter(index):
            value = base + (index * increment)
            return '{}{}'.format(prefix, str(value).zfill(width))

        return _mixed_counter, None

    return None, 'Unsupported start format. Use numeric, alphabetic, or prefix+numeric (e.g. RM01).'


def _resolve_source_window(tokens, start, end=None):
    """Resolve a structured Start/End/Following source range."""
    if not tokens:
        return []
    direction = start.get('direction')
    if direction == 'start':
        start_pos = start['index'] - 1
        if start_pos < 0 or start_pos >= len(tokens):
            return []
    elif direction == 'end':
        start_pos = len(tokens) - start['index']
        if start_pos < 0:
            start_pos = 0
    else:
        raise ValueError('Invalid source start direction.')

    if end is None:
        end_pos = start_pos
    else:
        end_direction = end.get('direction')
        if end_direction == 'start':
            end_pos = end['index'] - 1
        elif end_direction == 'end':
            end_pos = len(tokens) - end['index']
        elif end_direction == 'following':
            end_pos = start_pos + end['count']
        else:
            raise ValueError('Invalid source end direction.')

    if end_pos < start_pos:
        return []
    end_pos = min(end_pos, len(tokens) - 1)
    return tokens[start_pos:end_pos + 1]


def _resolve_source_selection(tokens, selection):
    if selection.get('kind') == 'range':
        return _resolve_source_window(
            tokens, selection['start'], selection['end'])
    if selection.get('kind') == 'single':
        position = selection['position']
        return _resolve_source_window(tokens, position, None)
    raise ValueError('Invalid source selection kind.')


def _resolve_selected_tokens(tokens, selections, separator):
    resolved_parts = []
    for selection in selections:
        window = _resolve_source_selection(tokens, selection)
        resolved_parts.append(separator.join(window))
    return separator.join(part for part in resolved_parts if part)


def _resolve_tokenized_parameter(item, value):
    tokenizer = build_tokenizer(item['delimiters'])
    tokens = tokenizer('' if value is None else str(value))
    return _resolve_selected_tokens(
        tokens, item['selections'], item.get('separator', ''))


def evaluate_composition(input_text, composition, parameter_values,
                         tokenizer_func=None, sequence_seeds=None,
                         row_index=0, warnings=None):
    """Evaluate an ordered structured composition into one output string."""
    validate_composition(composition)
    if tokenizer_func is None:
        tokenizer_func = tokenize
    tokens = tokenizer_func(input_text)
    sequence_seeds = sequence_seeds or {}
    if warnings is None:
        warnings = []

    param_dict = {}
    if isinstance(parameter_values, dict):
        param_dict.update(parameter_values)

    param_dict['orig'] = '' if input_text is None else str(input_text)
    parts = []
    for operation_index, item in enumerate(composition['operations']):
        kind = item['kind']
        case = item.get('case', 'Unchanged')
        if kind == 'text':
            result = item.get('text', '')
        elif kind == 'source':
            selections = item['selections']
            result = _resolve_selected_tokens(
                tokens, selections, item.get('separator', ''))
            progression = item.get('progression')
            if progression:
                start = selections[0]['position']
                ref = 'val{}'.format(start['index'])
                source_value = _resolve_progression_source(ref, tokens, param_dict)
                if progression['kind'] == 'inc':
                    result, error = _increment_value(source_value, progression['step'])
                else:
                    seed_value = sequence_seeds.get(ref, '')
                    if not seed_value:
                        error = 'sequence seed is blank'
                        result = source_value
                    else:
                        result, error = _increment_value(
                            seed_value, row_index * progression['step'])
                        if error:
                            result = source_value
                if error:
                    warnings.append('{}: {}'.format(ref, error))
        elif kind == 'parameter':
            ref = item['parameter']
            result = param_dict.get(ref, '')
            if item.get('tokenize'):
                result = _resolve_tokenized_parameter(item, result)
            progression = item.get('progression')
            if progression:
                ref = _operation_progression_ref(operation_index, item)
                source_value = _resolve_progression_source(
                    ref, tokens, param_dict, composition)
                if progression['kind'] == 'inc':
                    result, error = _increment_value(source_value, progression['step'])
                else:
                    seed_value = sequence_seeds.get(ref, '')
                    if not seed_value:
                        error = 'sequence seed is blank'
                        result = source_value
                    else:
                        result, error = _increment_value(
                            seed_value, row_index * progression['step'])
                        if error:
                            result = source_value
                if error:
                    warnings.append('{}: {}'.format(ref, error))
        elif kind == 'original':
            result = param_dict['orig']
            progression = item.get('progression')
            if progression:
                ref = 'orig'
                source_value = _resolve_progression_source(ref, tokens, param_dict)
                if progression['kind'] == 'inc':
                    result, error = _increment_value(source_value, progression['step'])
                else:
                    seed_value = sequence_seeds.get(ref, '')
                    if not seed_value:
                        error = 'sequence seed is blank'
                        result = source_value
                    else:
                        result, error = _increment_value(
                            seed_value, row_index * progression['step'])
                        if error:
                            result = source_value
                if error:
                    warnings.append('{}: {}'.format(ref, error))
        elif kind == 'counter':
            start = item.get('start', 'A')
            increment = item.get('increment', 1)
            generator, error = build_counter_generator(
                start, str(increment))
            if error:
                warnings.append('Counter: {}'.format(error))
                result = param_dict.get('counter', '')
            else:
                result = generator(row_index)
        else:
            raise ValueError('Unknown operation kind: {}'.format(kind))
        parts.append(apply_case_conversion(result, case))
    return ''.join(parts)


