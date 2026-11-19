"""Pure XML change for a declared SNO-only pre-firstboot inspection gate."""
import xml.etree.ElementTree as ET


def set_gate(xml, expected_uuid, enabled):
    root = ET.fromstring(xml)
    if root.findtext('uuid') != expected_uuid or root.findtext('name') != 'gobase_master_0':
        raise ValueError('Setup gate requires the retained initial SNO identity')
    if root.findtext('on_poweroff') != 'destroy':
        raise ValueError('Poweroff must not auto-restart the guest')
    previous, desired = ('restart', 'destroy') if enabled else ('destroy', 'restart')
    for field in ('on_reboot', 'on_crash'):
        matches = root.findall(field)
        if len(matches) != 1 or matches[0].text != previous:
            raise ValueError('Unexpected original lifecycle behavior: ' + field)
        matches[0].text = desired
    return ET.tostring(root, encoding='unicode')
