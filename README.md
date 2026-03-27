# Copy Paste Universal for Maya

A versatile, context-aware clipboard tool designed for Autodesk Maya. It enhances the workflow of animators and riggers by allowing intelligent copying and pasting of attributes, keyframes, and animations between different objects.

## Features

- **Smart Copying Priorities**: Context-aware copying based on selection:
  1. **Graph Editor Keys**: Copies keys if you have keyframes selected in the Graph Editor.
  2. **Channel Box Selection**: Copies specifically highlighted channels in the Channel Box (e.g., Translate Y and Rotate Z).
  3. **Keyed Channels (Fallback)**: Checks the object and copies all keyed channel values, or defaults to Translate/Rotate/Scale.
- **Cross-Object Pasting**: Loosely matches object names (ignoring numbers and namespaces) to allow copying attributes from one character/rig to another (e.g., `Rig_A:Arm_CTRL` to `Rig_B:Arm_CTRL`).
- **Save/Load Presets**: Save your clipboard data into `.json` presets to build a library of poses or animation data to use later.
- **Insert Key**: Utility to easily insert a keyframe at the current frame without altering existing curve shapes.
- **Dockable UI**: The tool generates a custom Maya user interface that can be docked neatly into your daily Maya layout.

## Installation / Usage

1. Copy the `copy_paste_universal.py` and `launch_UI.py` files to a location accessible to your Maya scripts folder.
2. In Maya, open the Script Editor and paste the contents of `launch_UI.py` into a Python tab, or drag the script to your shelf to create a button:
   ```python
   import sys
   from importlib import reload

   script_dir = r"path\to\your\folder" # Adjust this path
   if script_dir not in sys.path:
       sys.path.append(script_dir)
   
   import copy_paste_universal
   reload(copy_paste_universal)
   copy_paste_universal.open_transform_ui()
   ```

## Requirements
- Autodesk Maya (tested with recent versions supporting `workspaceControl` and Python).
