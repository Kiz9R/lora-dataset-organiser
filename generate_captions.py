"""Deprecated compatibility launcher for the command-line interface.

The former duplicated implementation has been removed so business behavior
cannot drift. Existing shortcuts that invoke this filename still reach the
supported CLI.
"""

from main import main


if __name__ == "__main__":
    print("Note: generate_captions.py is deprecated; use 'python main.py'.")
    main()
