"""Declarative CAD ownership, never a command or an executable plugin path."""
import re
from .common import require

ENGINES = ('simplecad', 'solidcraft', 'text-to-cad')
_ALIASES = {'simplecadapi':'simplecad', 'text-2-cad':'text-to-cad'}
_LABELS = {'simplecad':'SimpleCAD', 'solidcraft':'SolidCraft', 'text-to-cad':'text-to-cad'}


def canonical(name):
    require(isinstance(name, str) and re.fullmatch('[A-Za-z][A-Za-z0-9_.-]{0,63}', name),
            'invalid CAD provider identifier')
    return _ALIASES.get(name.lower(), name.lower())


def resolve(case):
    """Absent a declaration, only legacy registered driver owners are recognized."""
    cfg = case.get('design', {}).get('cad')
    dfma = case.get('dfma', {})
    rows = [*dfma.get('drivers', []), *dfma.get('locating', {}).get('parameters', [])]
    ids = {canonical(r.get('owner')) for r in rows}
    require(len(ids) <= 1, 'one CAD owner per revision')
    if 'cad' not in case.get('design', {}):
        key = next(iter(ids), None)
        require(not key or key in ENGINES, 'declare custom CAD owner and allowed outputs')
        return key
    require(isinstance(cfg, dict) and set(cfg) == {'provider', 'editable_parts'} and
            isinstance(cfg['editable_parts'], list), 'declare CAD provider and editable_parts')
    key = canonical(cfg['provider'])
    require(key not in ('agent','genovate','simplecae','simplecam','step','cad','review')
            and ids <= {key}, 'CAD owner mismatch or reserved role')
    declared = case.get('dfam', {}).get('spec', {}).get('cad_provider')
    if declared is not None:
        require(canonical(declared) == key, 'concept and CAD owners differ')
    allowed = cfg['editable_parts']
    custom = {p['id'] for p in case['parts'] if not p['stock']}
    require(len(allowed) == len(set(allowed)) and set(allowed) <= custom and
            all(r['part'] in allowed for r in rows if r.get('auto')), 'CAD scope excludes stock and locked parts')
    return key


def owner(case):
    key = resolve(case)
    return _LABELS.get(key, key or 'CAD')


def outputs(case):
    """Return the exact work order, including unbuilt custom parts."""
    resolve(case)
    pending = case.get('design', {}).get('pending_rebuild', [])
    require(isinstance(pending, list) and all(isinstance(k, str) and k.strip() for k in pending)
            and len(set(pending))==len(pending), 'pending_rebuild must contain distinct part IDs')
    requested = set(pending)
    requested.update(p['id'] for p in case['parts'] if not p['stock'] and not p.get('file'))
    cfg = case.get('design', {}).get('cad')
    if cfg is not None:
        require(requested <= set(cfg['editable_parts']), 'CAD work order exceeds edit permission')
    return requested
