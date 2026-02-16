import maya.cmds as cmds
import maya.mel as mel
import json
import os
import re

_CLIPBOARD_DATA = None

# -----------------------
# Config persistence
# -----------------------

def get_config_path():
    """Gets the path for storing the config file in the user's Maya prefs."""
    prefs_dir = cmds.internalVar(userPrefDir=True)
    return os.path.join(prefs_dir, "copyPasteUniversal_config.json")

def save_last_used_dir(path):
    """Saves the specified directory path to the JSON config file."""
    if not path or not os.path.isdir(path):
        return
    with open(get_config_path(), 'w') as f:
        json.dump({"last_dir": path}, f)

def load_last_used_dir():
    """Loads the last used directory path from the JSON config file."""
    path = get_config_path()
    if os.path.exists(path):
        try:
            with open(path, 'r') as f:
                config_data = json.load(f)
                return config_data.get("last_dir", "")
        except json.JSONDecodeError:
            cmds.warning(f"Config file at {path} is corrupted. Using default.")
            return ""
    return ""


# -----------------------
# Graph Editor Helpers
# -----------------------

def get_graph_editor_selection():
    """
    Check if the Graph Editor has selected keyframes or selected curves with values.
    Returns:
        'keys'   - if keyframes are explicitly selected in the Graph Editor
        'values' - if curves are active/visible in the Graph Editor (values selected)
        None     - if the Graph Editor has nothing relevant selected
    """
    # Priority 1: Check Global keyframe selection (handles most cases)
    # keyframeCount=True is fast and returns count of selected keys
    try:
        # Check specific Graph Editor selection connection if possible
        # This is more robust than global selection for the graph editor context
        graph_editor = "graphEditor1GraphEd"
        if cmds.animCurveEditor(graph_editor, exists=True):
             # 1. Check for specific highlighted curves (active but maybe no keys selected)
             # contentIsObsolete check helps filter out stale panels
             if cmds.animCurveEditor(graph_editor, q=True, curvesShown=True):
                 # Now check if there are actual keys selected on these curves
                 # using the global selection query often works, but let's be specific if we can
                 selected_keys = cmds.keyframe(q=True, sl=True, keyframeCount=True)
                 if selected_keys:
                     print(f"Debug: Found {selected_keys} keys selected.")
                     return 'keys'
                 else:
                     # Curves are shown, but no keys selected.
                     # This might mean the user wants to operate on the *curves* (like insert key)
                     # rather than copy specific keys.
                     return 'curves'

    except Exception:
        pass

    # Fallback: Logic for selected selection (standard)
    key_count = cmds.keyframe(q=True, sl=True, keyframeCount=True)
    if key_count:
        return 'keys'
    
    # Priority 1c: Check if any animCurve nodes are explicitly selected
    selected_curves = cmds.ls(sl=True, type='animCurve')
    if selected_curves:
        return 'keys'

    return None


def get_keyed_channel_values(obj):
    """
    For a given object, find all channels that have animation curves (keys)
    and return their current values as a dictionary.
    """
    data = {}
    
    # Optimized (Fast): Get all animCurve connections in one go.
    # We query 'obj' for incoming connections (source=True) of type 'animCurve'.
    # connections=True with plugs=True returns pairs: [CurvePlug, ObjectPlug, CurvePlug, ObjectPlug...]
    # This avoids iterating through every curve and querying back.
    connections = cmds.listConnections(
        obj, 
        type='animCurve', 
        connections=True, 
        plugs=True, 
        source=True, 
        destination=False
    ) or []

    # connections is a flat list of pairs [CurvePlug, ObjectPlug] (or vice versa).
    # We iterate by 2 to process each pair.
    for i in range(0, len(connections), 2):
        plug1 = connections[i]
        plug2 = connections[i+1]
        
        # Identify which plug belongs to our object
        obj_plug = None
        if plug1.startswith(obj + "."):
            obj_plug = plug1
        elif plug2.startswith(obj + "."):
            obj_plug = plug2
            
        if obj_plug:
            # Extract the attribute name from the plug
            attr_name = obj_plug.split('.', 1)[1]
            try:
                # Get the current value
                val = cmds.getAttr(obj_plug)
                data[attr_name] = val
            except Exception:
                pass

    return data


# -----------------------
# Core Transform Functions
# -----------------------

def get_channelbox_transforms(obj):
    """
    Return attributes from Channel Box.
    If channels are selected, save *only* those channels (including custom attrs).
    If no channels are selected, save all 9 default transform channels (T, R, S).
    """
    data = {}
    
    selected_attrs = cmds.channelBox('mainChannelBox', q=True, selectedMainAttributes=True) or []
    
    compound_to_individual = {
        'translate': ['translateX', 'translateY', 'translateZ'],
        'rotate': ['rotateX', 'rotateY', 'rotateZ'],
        'scale': ['scaleX', 'scaleY', 'scaleZ']
    }
    
    if selected_attrs:
        # --- Mode 1: Save ONLY selected channels ---
        for attr in selected_attrs:
            full_attr_name = f"{obj}.{attr}"
            attr_lower = attr.lower()
            try:
                if attr_lower in compound_to_individual:
                    # User selected a compound T,R,S attr (e.g., "Translate")
                    values = cmds.getAttr(full_attr_name)[0]
                    individual_attrs = compound_to_individual[attr_lower]
                    data[individual_attrs[0]] = values[0]
                    data[individual_attrs[1]] = values[1]
                    data[individual_attrs[2]] = values[2]
                
                # Save *any other* attribute that is selected
                elif cmds.attributeQuery(attr, node=obj, exists=True):
                    val = cmds.getAttr(full_attr_name)
                    data[attr] = val

            except Exception as e:
                print(f"Could not get selected attr '{attr}' for '{obj}': {e}")
                
    else:
        # --- Mode 2: No channels selected, save all available T, R, S ---
        for compound_attr, individual_attrs in compound_to_individual.items():
            try:
                if cmds.attributeQuery(compound_attr, node=obj, exists=True):
                    values = cmds.getAttr(f"{obj}.{compound_attr}")[0]
                    data[individual_attrs[0]] = values[0]
                    data[individual_attrs[1]] = values[1]
                    data[individual_attrs[2]] = values[2]
            except Exception as e:
                print(f"Could not get compound attr '{compound_attr}' for '{obj}': {e}")
                pass
                
    return data


def save_transforms_to_json(file_path, objects):
    """Saves the attributes of the given objects to a JSON file."""
    data = {}
    for obj in objects:
        if not cmds.objExists(obj):
            cmds.warning(f"Object {obj} does not exist, skipping.")
            continue
        
        obj_data = get_channelbox_transforms(obj)
        if not obj_data:
            cmds.warning(f"No valid/keyable channels found for {obj}. Skipping.")
            continue
            
        data[obj] = obj_data

    if not data:
        cmds.warning("No data was collected from selection.")
        return False

    try:
        with open(file_path, 'w') as f:
            json.dump(data, f, indent=4)
        cmds.inViewMessage(amg=f'📋 Copied attributes from {len(objects)} object(s)', pos='topCenter', fade=True)
        return data
    except IOError as e:
        cmds.warning(f"Could not write file to {file_path}: {e}")
        return False


def save_keyed_transforms_to_json(file_path, objects):
    """
    Saves only the keyed channel values of the given objects to a JSON file.
    This is the fallback when nothing is selected in the Channel Box.
    """
    data = {}
    for obj in objects:
        if not cmds.objExists(obj):
            cmds.warning(f"Object {obj} does not exist, skipping.")
            continue

        obj_data = get_keyed_channel_values(obj)
        if not obj_data:
            cmds.warning(f"No keyed channels found for {obj}. Skipping.")
            continue

        data[obj] = obj_data

    if not data:
        cmds.warning("No keyed channel data was collected from selection.")
        return False

    try:
        with open(file_path, 'w') as f:
            json.dump(data, f, indent=4)
        total_attrs = sum(len(v) for v in data.values())
        cmds.inViewMessage(amg=f'📋 Copied {total_attrs} keyed channel value(s) from {len(data)} object(s)', pos='topCenter', fade=True)
        return data
    except IOError as e:
        cmds.warning(f"Could not write file to {file_path}: {e}")
        return False


def load_transforms_from_json(file_path, selected_objects=None, target_channels=None, data_override=None):
    """
    Loads attributes from a JSON file and applies them.
    If target_channels is provided, it will map JSON values to those channels.
    If data_override is provided, it uses that data instead of reading from file.
    """
    data = {}
    if data_override:
        data = data_override
    elif not os.path.exists(file_path):
        cmds.warning(f"File not found: {file_path}")
        return
    else:
        try:
            with open(file_path, 'r') as f:
                data = json.load(f)
        except json.JSONDecodeError:
            cmds.warning(f"Could not read or decode JSON file: {file_path}")
            return
        except IOError as e:
            cmds.warning(f"Could not open file {file_path}: {e}")
            return

    if selected_objects:
        # Mode 1: Apply to selected objects in order
        file_keys = list(data.keys())
        if not file_keys:
            cmds.warning("Preset file is empty, no attributes to apply.")
            return
            
        for i, sel in enumerate(selected_objects):
            file_key = file_keys[i % len(file_keys)]
            if cmds.objExists(sel):
                apply_transform(sel, data[file_key], target_channels=target_channels)
            else:
                cmds.warning(f"Selected object {sel} does not exist, skipping.")
        
        if target_channels:
             cmds.inViewMessage(amg=f'🎨 Pasted values to selected channels', pos='topCenter', fade=True)
        else:
            cmds.inViewMessage(amg=f'🎨 Pasted attributes to {len(selected_objects)} object(s)', pos='topCenter', fade=True)
    
    else:
        # Mode 2: Apply by matching names (target_channels logic not supported here)
        if target_channels:
            cmds.warning("Channel Box loading is only supported for selected objects.")
            return
            
        scene_objects = cmds.ls(transforms=True)
        applied_count = 0
        for file_obj, transform_data in data.items():
            matched_obj = find_loose_match(file_obj, scene_objects)
            if matched_obj and cmds.objExists(matched_obj):
                apply_transform(matched_obj, transform_data)
                applied_count += 1
            else:
                if cmds.objExists(file_obj):
                    apply_transform(file_obj, transform_data)
                    applied_count += 1
        
        if applied_count > 0:
            cmds.inViewMessage(amg=f'🎨 Pasted {applied_count} attributes by name from {os.path.basename(file_path)}', pos='topCenter', fade=True)
        else:
            cmds.warning(f"No matching objects found in scene for presets in {os.path.basename(file_path)}.")


def apply_transform(obj, transform_data, target_channels=None):
    """
    Applies a dictionary of attributes to a single object.
    
    If target_channels is None (Normal Load):
        Applies data as key-to-key (e.g., "translateX" -> "translateX", "visibility" -> "visibility").
        Is backward-compatible with old format {"translate": [x,y,z]}.
    
    If target_channels is provided (ChannelBox Override Load):
        Maps the values from transform_data (in order) to the attributes
        listed in target_channels. Expands compound attrs (e.g., "translate").
    """
    
    compound_to_individual = {
        'translate': ['translateX', 'translateY', 'translateZ'],
        'rotate': ['rotateX', 'rotateY', 'rotateZ'],
        'scale': ['scaleX', 'scaleY', 'scaleZ']
    }
    
    # --- ChannelBox Override Load ---
    if target_channels:
        json_values = list(transform_data.values())
        if not json_values:
            cmds.warning("Preset file contains no values to apply.")
            return

        # Expand compound channels in the target list
        final_target_channels = []
        for attr in target_channels:
            attr_lower = attr.lower()
            if attr_lower in compound_to_individual:
                final_target_channels.extend(compound_to_individual[attr_lower])
            else:
                final_target_channels.append(attr)

        json_value_index = 0
        for target_attr in final_target_channels:
            if json_value_index >= len(json_values):
                json_value_index = 0 # Loop back to first JSON value
                
            value_to_apply = json_values[json_value_index]
            attr_name = f"{obj}.{target_attr}"
            
            try:
                if cmds.objExists(attr_name) and cmds.getAttr(attr_name, settable=True):
                    cmds.setAttr(attr_name, value_to_apply)
                    json_value_index += 1
                else:
                    print(f"Target attribute {attr_name} is locked or does not exist, skipping.")
            except Exception as e:
                 cmds.warning(f"Failed to set attribute {attr_name} (value: {value_to_apply}): {e}")

    # --- Normal Load ---
    else:
        for attr, value in transform_data.items():
            try:
                attr_name = f"{obj}.{attr}"
                
                # --- BACKWARD-COMPATIBILITY ---
                if attr.lower() in ('translate', 'rotate', 'scale') and isinstance(value, list):
                    if cmds.objExists(attr_name) and cmds.getAttr(attr_name, settable=True):
                        cmds.setAttr(attr_name, *value, type="double3")
                    else:
                        print(f"Old format attr {attr_name} is locked or does not exist, skipping.")
                
                # Apply *any other* attribute from the JSON
                elif cmds.objExists(attr_name) and cmds.getAttr(attr_name, settable=True):
                    cmds.setAttr(attr_name, value)
                
                else:
                    print(f"Attribute {attr_name} is locked, hidden, or does not exist, skipping.")
                
            except Exception as e:
                cmds.warning(f"Failed to set attribute {attr_name} (value: {value}): {e}")


def find_loose_match(file_obj_name, scene_objects):
    """
    Finds a scene object that matches the file name, ignoring digits and namespaces.
    """
    base_name_no_namespace = file_obj_name.split(':')[-1]
    base_pattern = re.sub(r'\d+', '', base_name_no_namespace)

    for scene_obj in scene_objects:
        scene_obj_no_namespace = scene_obj.split(':')[-1]
        scene_pattern = re.sub(r'\d+', '', scene_obj_no_namespace)
        
        if scene_pattern == base_pattern:
            return scene_obj
    return None

def clean_object_name_for_filename(obj_name):
    """
    Cleans an object name to be suitable for a filename.
    Example: 'CardboardBoxes_boxb_17_NS:puppet_C_all_CTL' -> 'CardboardBoxes_boxb_17'
    """
    if '_NS:' in obj_name:
        cleaned_name = obj_name.split('_NS:')[0]
    elif ':' in obj_name:
        cleaned_name = obj_name.split(':')[-1]
    else:
        cleaned_name = obj_name

    cleaned_name = re.sub(r'(_C_all_CTL|_all_CTL)$', '', cleaned_name, flags=re.IGNORECASE)
    cleaned_name = re.sub(r'[^\w\-_\.]', '_', cleaned_name)
    cleaned_name = re.sub(r'_{2,}', '_', cleaned_name)
    cleaned_name = cleaned_name.strip('_')

    return cleaned_name if cleaned_name else "UnnamedPreset"


# -----------------------
# UI Functions (Dockable)
# -----------------------

_UI_CONTENT_LAYOUT = "copyPasteUniversal_contentLayout"

def _build_ui_contents():
    """Builds the actual UI controls inside the workspace control."""
    # Prevent duplication: if the layout already exists, delete it first
    if cmds.columnLayout(_UI_CONTENT_LAYOUT, exists=True):
        cmds.deleteUI(_UI_CONTENT_LAYOUT)

    main_layout = cmds.columnLayout(_UI_CONTENT_LAYOUT, adj=True, rs=8, m=10)

    # --- Top-level Copy/Paste Buttons ---
    cmds.rowLayout(nc=3, adjustableColumn=3, columnWidth3=(140, 140, 140), cat=(1, 'both', 5), ad3=1)
    cmds.button(label="📋 Copy", height=40, bgc=(0.4, 0.7, 0.4),
                annotation="Copy selected channels (or all channels) from the selected object.",
                c=lambda *args: quick_save_preset('presetPathDisplay'))
    cmds.button(label="Paste 🎨", height=40, bgc=(0.8, 0.6, 0.4),
                annotation="Paste copied attributes onto the selected object.",
                c=lambda *args: quick_load_preset('loadPathDisplay'))
    
    # New "Insert Key" button
    cmds.button(label="➕ Insert Key", height=40, bgc=(0.4, 0.5, 0.6),
                annotation="Insert keyframe at current time (preserves curve shape).",
                c=lambda *args: insert_key_preserve_shape())
    cmds.setParent('..')
    
    # --- Priority Tips ---
    cmds.separator(h=5, style='none')
    cmds.text(label="Copy Priority:  Graph Editor Keys  →  Channel Box Selection  →  Keyed Channels", 
              align='center', font='smallBoldLabelFont')
    cmds.text(label="Tip: Select channels in the Channel Box to override paste target.", 
              align='center', font='smallObliqueLabelFont')
    
    cmds.separator(h=10, style='in')

    # --- Collapsible Frame for File Management ---
    cmds.frameLayout('fileManagementFrame', label="File Preset Management", collapsable=True, collapse=True, borderVisible=True, mw=5, mh=5)
    cmds.columnLayout(adj=True, rs=5, m=5)

    # --- Save Section ---
    cmds.frameLayout(label="Save Preset File", collapsable=False, borderVisible=True, mw=5, mh=5)
    cmds.columnLayout(adj=True, rs=5, m=5)
    save_row = cmds.rowLayout(nc=3, ad3=2, cw3=(340, 100, 60))
    
    preset_field = cmds.textField('presetPathDisplay', editable=False, text="", placeholderText="<Select an object or use 'Browse...'>")
    
    cmds.button(label="💾 Save Preset", bgc=(0.4, 0.7, 0.4),
                annotation="Save the copied attributes to the file shown.",
                c=lambda *args: quick_save_preset(preset_field))
    cmds.button(label="Browse...", c=lambda *args: browse_save_directory('presetPathDisplay', 'loadPathDisplay'))
    
    cmds.setParent('..')
    cmds.setParent('..')
    cmds.setParent('..')

    # --- Load Section ---
    cmds.frameLayout(label="Load Preset File", collapsable=False, borderVisible=True, mw=5, mh=5)
    cmds.columnLayout(adj=True, rs=5, m=5)
    load_row = cmds.rowLayout(nc=3, ad3=2, cw3=(340, 100, 60))

    load_field = cmds.textField('loadPathDisplay', editable=False, text="", placeholderText="<Use 'Browse...' to select a preset>")
    
    cmds.button(label="📂 Load Preset", bgc=(0.8, 0.6, 0.4),
                annotation="Load attributes from the file shown and apply them.",
                c=lambda *args: quick_load_preset(load_field))
    cmds.button(label="Browse...", c=lambda *args: browse_load_file('loadPathDisplay', 'presetPathDisplay'))

    cmds.setParent('..')
    cmds.setParent('..')
    cmds.setParent('..')
    
    # --- Directory Memory ---
    cmds.text(label="Last Used Directory (auto-saved):", align='left', fn='smallBoldLabelFont')
    cmds.textField('lastUsedDirField', text=load_last_used_dir(), editable=False, fn='smallObliqueLabelFont')
    
    cmds.setParent('..')
    cmds.setParent('..')

    cmds.setParent(main_layout)
    
    update_save_field_from_selection()


def open_transform_ui():
    """Creates and shows the main dockable UI window using workspaceControl."""
    workspace_name = "copyPasteUniversalWorkspace"
    
    # Delete existing workspace control if it exists
    if cmds.workspaceControl(workspace_name, exists=True):
        cmds.deleteUI(workspace_name)

    # Create the dockable workspace control
    cmds.workspaceControl(
        workspace_name,
        label="Channel Box Copy/Paste",
        initialWidth=500,
        initialHeight=360,
        minimumWidth=400,
        retain=False,  # Don't retain when closed — recreate fresh
        uiScript="import copy_paste_universal; copy_paste_universal._build_ui_contents()"
    )
    
    # UI contents are built via the uiScript callback automatically.
    
    # Set up selection changed script job parented to the workspace
    cmds.scriptJob(event=["SelectionChanged", update_save_field_from_selection], protected=True, parent=workspace_name)


def update_save_field_from_selection(*args):
    """
    Updates the 'presetPathDisplay' field based on the current selection.
    """
    if not cmds.textField('presetPathDisplay', exists=True):
        return
        
    last_dir = load_last_used_dir()
    
    if not last_dir:
        last_dir = cmds.internalVar(userPrefDir=True)
        
    selected = cmds.ls(sl=True)
    
    suggested_filename = "MyPreset.json"
    
    if selected:
        cleaned_name = clean_object_name_for_filename(selected[0])
        suggested_filename = f"{cleaned_name}.json"

    if last_dir:
        full_path = os.path.join(last_dir, suggested_filename)
    else:
        full_path = suggested_filename
    
    try:
        cmds.textField('presetPathDisplay', e=True, text=full_path)
    except RuntimeError as e:
        print(f"Error updating 'presetPathDisplay': {e}")


def browse_save_directory(preset_field_ui, load_field_ui):
    """
    Opens a dialog to pick a save file.
    Updates BOTH display fields and the last-used-dir field.
    """
    start_dir = load_last_used_dir()
    
    current_path = cmds.textField(preset_field_ui, q=True, text=True)
    suggested_filename = os.path.basename(current_path)
    if not suggested_filename:
        suggested_filename = "MyPreset.json"
    
    dialog_args = {
        "fileMode": 0,
        "caption": "Save Preset As...",
        "fileFilter": "JSON Files (*.json)",
        "startingDirectory": start_dir if start_dir and os.path.exists(start_dir) else None,
        "okCaption": "Save",
        "dialogStyle": 2,
        "fileName": suggested_filename
    }
    
    file_path = cmds.fileDialog2(**dialog_args)

    if file_path:
        full_path = file_path[0]
        if not full_path.lower().endswith(".json"):
            full_path += ".json"
        
        file_dir = os.path.dirname(full_path)
        
        try:
            cmds.textField(preset_field_ui, e=True, text=full_path)
            cmds.textField(load_field_ui, e=True, text=full_path)
            cmds.textField('lastUsedDirField', e=True, text=file_dir)
            save_last_used_dir(file_dir)
        except RuntimeError as e:
            print(f"Error updating UI fields: {e}")


def browse_load_file(load_field_ui, preset_field_ui):
    """
    Opens a dialog to pick a JSON file to load.
    Updates BOTH display fields and the last-used-dir field.
    """
    start_dir = load_last_used_dir()
    
    dialog_args = {
        "fileMode": 1,
        "caption": "Select JSON Preset to Load",
        "fileFilter": "JSON Files (*.json)",
        "startingDirectory": start_dir if start_dir and os.path.exists(start_dir) else None,
        "okCaption": "Open",
        "dialogStyle": 2
    }
    
    file_path = cmds.fileDialog2(**dialog_args)
    if file_path:
        full_path = file_path[0]
        file_dir = os.path.dirname(full_path)
        
        try:
            cmds.textField(load_field_ui, e=True, text=full_path)
            cmds.textField(preset_field_ui, e=True, text=full_path)
            cmds.textField('lastUsedDirField', e=True, text=file_dir)
            save_last_used_dir(file_dir)
        except RuntimeError as e:
            print(f"Error updating UI fields: {e}")


def quick_save_preset(preset_field):
    """
    Saves the preset OR copies keyframes to the internal clipboard
    based on the 3-tier priority:
      1. Graph Editor keyframes selected -> copyKey
      2. Channel Box channels selected   -> save those channel values
      3. Nothing selected (just object)  -> save only keyed channel values
    """
    
    # --- PRIORITY 1: Graph Editor keyframes ---
    # Use smarter detection: selected keys OR active curves in Graph Editor
    # --- PRIORITY 1: Graph Editor keyframes ---
    # Use smarter detection: selected keys OR active curves in Graph Editor
    if get_graph_editor_selection() == 'keys':
        # Use standard cmds.copyKey() - this works reliably and respects selection
        cmds.copyKey()
        cmds.optionVar(sv=("copyPasteUniversal_mode", "keys"))
        cmds.inViewMessage(amg=f'📋 Copied keyframes', pos='topCenter', fade=True)
        return
    
    # --- PRIORITY 2: Channel Box channels selected ---
    selected_channels = cmds.channelBox('mainChannelBox', q=True, selectedMainAttributes=True) or []
    
    selected = cmds.ls(sl=True)
    if not selected:
        cmds.warning("Please select at least one object to save attributes.")
        return

    clipboard_file = os.path.join(cmds.internalVar(userPrefDir=True), "copyPasteUniversal_CLIPBOARD.json")
    
    global _CLIPBOARD_DATA
    if selected_channels:
        # Channels are highlighted in the Channel Box — save those specific values
        cmds.optionVar(sv=("copyPasteUniversal_mode", "attributes"))
        saved_data = save_transforms_to_json(clipboard_file, selected)
        if saved_data:
            _CLIPBOARD_DATA = saved_data
            cmds.inViewMessage(amg=f'📋 Copied selected channel values to clipboard', pos='topCenter', fade=True)
        
        # Also try to update the file preset field if the UI is open
        _try_update_preset_ui(preset_field, clipboard_file)
        return
    
    # --- PRIORITY 3: No channels selected, just object — save only keyed channels ---
    cmds.optionVar(sv=("copyPasteUniversal_mode", "attributes"))
    saved_data = save_keyed_transforms_to_json(clipboard_file, selected)
    if not saved_data:
        # Fallback: if no keyed channels at all, save the default T/R/S
        cmds.warning("No keyed channels found. Saving default transform channels instead.")
        saved_data = save_transforms_to_json(clipboard_file, selected)
    
    if saved_data:
        _CLIPBOARD_DATA = saved_data

    _try_update_preset_ui(preset_field, clipboard_file)


def _try_update_preset_ui(preset_field, file_path):
    """Helper to update the UI preset/load fields if they exist."""
    try:
        if isinstance(preset_field, str) and cmds.textField(preset_field, exists=True):
            cmds.textField(preset_field, e=True, text=file_path)
        if cmds.textField('loadPathDisplay', exists=True):
            cmds.textField('loadPathDisplay', e=True, text=file_path)
        save_dir = os.path.dirname(file_path)
        if save_dir and cmds.textField('lastUsedDirField', exists=True):
            cmds.textField('lastUsedDirField', e=True, text=save_dir)
            save_last_used_dir(save_dir)
    except RuntimeError:
        pass  # UI not open, that's fine


def quick_load_preset(load_field):
    """
    Loads a preset OR pastes keyframes from the internal clipboard
    based on context.
    Checks for selected channels in the channel box to override paste targets.
    """
    
    # 1. Check for Channel Box override first. This *always* means attribute paste.
    target_channels = cmds.channelBox('mainChannelBox', q=True, selectedMainAttributes=True) or []
    
    if not target_channels:
        # 2. If no channel override, check the "mode" from the optionVar
        mode = "attributes"
        if cmds.optionVar(exists="copyPasteUniversal_mode"):
            mode = cmds.optionVar(q="copyPasteUniversal_mode")
        
        if mode == 'keys':
            try:
                # Standard-like Behavior via Python:
                # 1. Check Time Slider for specific range (Shift+Drag)
                gPlayBackSlider = mel.eval('$tmpVar=$gPlayBackSlider')
                if cmds.timeControl(gPlayBackSlider, q=True, rangeVisible=True):
                    # Paste into the selected range (Fit to range) - "Standard behavior" for ranges
                    range_start, range_end = cmds.timeControl(gPlayBackSlider, q=True, rangeArray=True)
                    cmds.pasteKey(time=(range_start, range_end), option="fit", copies=1, connect=0)
                    cmds.inViewMessage(amg='🎨 Pasted keyframes (Fit to Range)', pos='topCenter', fade=True)
                else:
                    # 2. Paste at CURRENT TIME (Standard behavior for point click)
                    # Use 'time=(current_time, current_time)' to force paste at playhead
                    current_time = cmds.currentTime(q=True)
                    cmds.pasteKey(time=(current_time, current_time), option="merge", copies=1, connect=0, timeOffset=0)
                    cmds.inViewMessage(amg='🎨 Pasted keyframes', pos='topCenter', fade=True)
            except Exception as e:
                cmds.warning(f"Failed to paste keys. Error: {e}")
            return
            
    # If we are here, it's an attribute paste (from file or clipboard)
    selected = cmds.ls(sl=True)
    
    # Try internal clipboard RAM first (Instant)
    global _CLIPBOARD_DATA
    data_to_use = None
    
    # Check if UI field has a custom path that is NOT the clipboard file
    # If the user manually selected a file in the UI, we should probably favor that over RAM clipboard?
    # Or matches logic: "Use clipboard file if it exists, otherwise fall back to the UI field"
    # But now we have RAM clipboard.
    
    clipboard_file = os.path.join(cmds.internalVar(userPrefDir=True), "copyPasteUniversal_CLIPBOARD.json")

    preset_name_or_path = ""
    if isinstance(load_field, str) and cmds.textField(load_field, exists=True):
        preset_name_or_path = cmds.textField(load_field, q=True, text=True).strip()
    
    # Determine source:
    use_ram = False
    file_path = None
    
    # 1. If user is pointing to a specific custom file in UI, use that (Disk).
    #    (If preset_name_or_path is set And it is NOT the default clipboard file)
    is_custom_file = (preset_name_or_path 
                      and os.path.exists(preset_name_or_path) 
                      and os.path.normpath(preset_name_or_path) != os.path.normpath(clipboard_file))
                      
    if is_custom_file:
         file_path = preset_name_or_path
    
    # 2. Else if we have RAM data, use that (Instant).
    elif _CLIPBOARD_DATA:
         use_ram = True
         data_to_use = _CLIPBOARD_DATA
         
    # 3. Else fallback to clipboard file on disk.
    elif os.path.exists(clipboard_file):
         file_path = clipboard_file
         
    # 4. Fallback to UI path if it was the clipboard file but didn't trigger check #1 (redundant but safe)
    elif preset_name_or_path and os.path.exists(preset_name_or_path):
         file_path = preset_name_or_path
         
    else:
        cmds.warning("No clipboard data found. Use Copy first, or browse for a preset file.")
        return
    
    if not selected:
        cmds.warning("No objects selected. Applying attributes by matching names.")
        load_transforms_from_json(file_path if file_path else "RAM", [], target_channels=None, data_override=data_to_use) 
    else:
        target_channels = cmds.channelBox('mainChannelBox', q=True, selectedMainAttributes=True) or []
        
        if not target_channels:
            target_channels = None
            
        load_transforms_from_json(file_path if file_path else "RAM", selected, target_channels=target_channels, data_override=data_to_use)
    

# -----------------------
# New Graph Editor Helper
# -----------------------

def insert_key_preserve_shape():
    """
    Inserts a keyframe at the current time for the active selection.
    Crucially, uses insert=True to preserve the shape of the existing curve.
    
    Priority:
    1. Selected keys/curves in Graph Editor.
    2. Selected channels in Channel Box.
    3. Selected objects (all keyable attributes).
    """
    current_time = cmds.currentTime(q=True)
    
    # 1. Graph Editor Selection
    # If keys are selected, or curves are highlighted, key those specific curves.
    try:
        graph_editor = "graphEditor1GraphEd"
        if cmds.animCurveEditor(graph_editor, exists=True):
             curves = cmds.animCurveEditor(graph_editor, q=True, curvesShown=True)
             if curves:
                 # Insert keys on these specific curves at current time
                 # insert=True preserves the curve shape (tangents)
                 cmds.setKeyframe(curves, insert=True, time=(current_time, current_time))
                 cmds.inViewMessage(amg=f'➕ Inserted keys on {len(curves)} active curves', pos='topCenter', fade=True)
                 return
    except Exception:
        pass

    # 2. Channel Box Selection
    selected_attrs = cmds.channelBox('mainChannelBox', q=True, selectedMainAttributes=True) or []
    selected_objs = cmds.ls(sl=True)
    
    if selected_attrs and selected_objs:
        for obj in selected_objs:
            for attr in selected_attrs:
                # Construct connection to find the animCurve if it exists? 
                # Or just setKeyframe on the attribute.
                # setKeyframe(insert=True) works on attributes too if they have curves.
                # If they don't have curves, we probably want to just set a normal key?
                # Let's try insert=True first.
                try:
                    cmds.setKeyframe(obj, attribute=attr, insert=True, time=(current_time, current_time))
                except Exception:
                    # If no curve exists, insert=True might fail or do nothing.
                    # Fallback to standard keyframe if we want to force a key?
                    # "Insert" usually implies adding to an existing curve.
                    # If user wants to key a new channel, they likely use 'S'.
                    # Let's assume this tool is for *refining* animation (Graph Editor focus).
                    pass
        cmds.inViewMessage(amg=f'➕ Inserted keys on {len(selected_attrs)} channels', pos='topCenter', fade=True)
        return

    # 3. Object Selection
    if selected_objs:
        # Insert on all curves of selected object
        cmds.setKeyframe(selected_objs, insert=True, time=(current_time, current_time))
        cmds.inViewMessage(amg=f'➕ Inserted keys on {len(selected_objs)} objects', pos='topCenter', fade=True)
        return
        
    cmds.warning("Nothing selected to insert keys on.")


# -----------------------
# Hotkey-Only Functions
# -----------------------

def hotkey_copy():
    """
    Context-aware COPY command for a hotkey.
    3-tier priority:
      1. Graph Editor keyframes selected -> copyKey (ignores time slider)
      2. Channel Box channels selected   -> save those specific values
      3. Just object selected            -> save only keyed channel values
    Does NOT require the UI.
    """
    # --- PRIORITY 1: Graph Editor keyframes ---
    # Use smarter detection: selected keys OR active curves in Graph Editor
    # --- PRIORITY 1: Graph Editor keyframes ---
    # Use smarter detection: selected keys OR active curves in Graph Editor
    if get_graph_editor_selection() == 'keys':
        # Standard copy
        cmds.copyKey()
        cmds.optionVar(sv=("copyPasteUniversal_mode", "keys"))
        cmds.inViewMessage(amg=f'📋 Copied keyframes', pos='topCenter', fade=True)
        return
    
    # Need at least one object selected for the remaining tiers
    selected = cmds.ls(sl=True)
    if not selected:
        cmds.warning("Please select at least one object to copy attributes.")
        return

    clipboard_file = os.path.join(cmds.internalVar(userPrefDir=True), "copyPasteUniversal_CLIPBOARD.json")

    # --- PRIORITY 2: Channel Box channels selected ---
    global _CLIPBOARD_DATA
    selected_channels = cmds.channelBox('mainChannelBox', q=True, selectedMainAttributes=True) or []
    
    if selected_channels:
        cmds.optionVar(sv=("copyPasteUniversal_mode", "attributes"))
        saved_data = save_transforms_to_json(clipboard_file, selected)
        if saved_data:
            _CLIPBOARD_DATA = saved_data
            cmds.inViewMessage(amg='📋 Copied selected channel values to clipboard', pos='topCenter', fade=True)
        return

    # --- PRIORITY 3: No channels selected — save only keyed channels ---
    cmds.optionVar(sv=("copyPasteUniversal_mode", "attributes"))
    saved_data = save_keyed_transforms_to_json(clipboard_file, selected)
    if not saved_data:
        # Fallback: if no keyed channels, save default T/R/S
        cmds.warning("No keyed channels found. Saving default transform channels instead.")
        saved_data = save_transforms_to_json(clipboard_file, selected)
    
    if saved_data:
        _CLIPBOARD_DATA = saved_data


def hotkey_paste():
    """
    Context-aware PASTE command for a hotkey.
    Checks for "key" or "attribute" mode and pastes from the
    clipboard. Checks for channel box override. Does NOT require the UI.
    """
    
    # 1. Check for Channel Box override first. This *always* means attribute paste.
    target_channels = cmds.channelBox('mainChannelBox', q=True, selectedMainAttributes=True) or []
    
    if not target_channels:
        # 2. If no channel override, check the "mode" from the optionVar
        mode = "attributes"
        if cmds.optionVar(exists="copyPasteUniversal_mode"):
            mode = cmds.optionVar(q="copyPasteUniversal_mode")
        
        if mode == 'keys':
            try:
                # Standard-like Behavior via Python:
                gPlayBackSlider = mel.eval('$tmpVar=$gPlayBackSlider')
                if cmds.timeControl(gPlayBackSlider, q=True, rangeVisible=True):
                    # Paste into the selected range (Fit to range)
                    range_start, range_end = cmds.timeControl(gPlayBackSlider, q=True, rangeArray=True)
                    cmds.pasteKey(time=(range_start, range_end), option="fit", copies=1, connect=0)
                    cmds.inViewMessage(amg='🎨 Pasted keyframes (Fit to Range)', pos='topCenter', fade=True)
                else:
                    # Paste at current time
                    current_time = cmds.currentTime(q=True)
                    cmds.pasteKey(time=(current_time, current_time), option="merge", copies=1, connect=0, timeOffset=0)
                    cmds.inViewMessage(amg='🎨 Pasted keyframes', pos='topCenter', fade=True)
            except Exception as e:
                cmds.warning(f"Failed to paste keys. Error: {e}")
            return
            
    # If we are here, it's an attribute paste
    selected = cmds.ls(sl=True)
    if not selected:
        cmds.warning("Please select at least one object to paste attributes.")
        return

    clipboard_file = os.path.join(cmds.internalVar(userPrefDir=True), "copyPasteUniversal_CLIPBOARD.json")

    # Try Memory First
    global _CLIPBOARD_DATA
    data_to_use = None
    file_path_for_msg = clipboard_file
    
    if _CLIPBOARD_DATA:
        data_to_use = _CLIPBOARD_DATA
        file_path_for_msg = "RAM"
    elif os.path.exists(clipboard_file):
        # file_path_for_msg already set
        pass
    else:
        cmds.warning("No clipboard data found. Use hotkey_copy() first.")
        return

    load_transforms_from_json(file_path_for_msg, selected, target_channels=target_channels if target_channels else None, data_override=data_to_use)


# -----------------------
# Run UI
# -----------------------
#
# To launch the dockable UI, run:
# import copy_paste_universal
# copy_paste_universal.open_transform_ui()
#
# To set up hotkeys, use:
# import copy_paste_universal
# copy_paste_universal.hotkey_copy()
# import copy_paste_universal
# copy_paste_universal.hotkey_paste()