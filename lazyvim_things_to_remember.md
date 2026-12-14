# LazyVim Things to Remember

- Text Case
  - Can change the case of text
    - Keybinding: `ga`
  - Case-aware substitutions
    - `:Subs/foo_bar/fizz_buzz` after selecting text (could use seek surround
    with `S`)

- Vim commands on multiple lines
  - `:s` for `:substitute`
  - `:write <filename>` to write out the selected lines to a new file
  - `:norm` to perform vim normal mode commands on selected lines
  - `:g` (for `:global`) to run commands on lines matching a pattern
    - `:<range>g/pattern/command`

- Command line editor
  - Use `q:` to open the command line window
  - Navigate with normal mode commands
  - Press `Enter` to execute the command

- Recording Macros
  - Start recording with `q` followed by a register (e.g., `qa` to record in
  register `a`)
  - Stop recording with `q`
  - Play back the macro with `@` followed by the register (e.g., `@a`)

- Operator Pending Mode
  - Allows you to use operators with motions
  - Example: `d` (delete) followed by a motion like `w` (word) to delete a word

- Commenting with `gc`
  - Start a comment on the line above or below with `gcO` or `gco`

- Re-flowing text with `gw`
  - `gww` will do the current line, or visually select text and then `gw`

- Spell checking
  - Toggle spell checking with `<Space>us`
  - Navigate to next/previous misspelled word with `]s` and `[s`
  - Add word to dictionary with `zg`
  - Remove word from dictionary with `zw`
  - Get suggestions for misspelled word with `z=`

- Finding help with `:helpgrep <search term>`

- Incrementing/Decrementing numbers, booleans, months, etc with `Ctrl-a` and `Ctrl-x`
