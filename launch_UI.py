"""
Script to launch the Copy Paste Universal UI in Maya.
Copy this entire script and paste it into a Python tab in the Script Editor,
or drag it to your shelf to create a button.
"""
import sys
import os
from importlib import reload

# Add the directory containing the script to Python path
script_dir = r"c:\Users\Nathan\Documents\code\Copy paste"
if script_dir not in sys.path:
    sys.path.append(script_dir)

# Import the module
try:
    import copy_paste_universal
    reload(copy_paste_universal) # Reload to pick up any changes
    
    # Launch the UI
    copy_paste_universal.open_transform_ui()
    
except ImportError as e:
    print(f"Error importing copy_paste_universal: {e}")
    print(f"Ensure that {script_dir} contains copy_paste_universal.py")
