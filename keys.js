/* rekordbox 7's default keyboard shortcuts, from its "Default Keyboard Shortcut Reference" (rekordbox 7.0.5,
 * cdn.rekordbox.com), Performance 1 and Performance 2, and which of them The Crate's Cue Editor does.
 * Each row: [group, what it does, its key (one for both decks, or [deck 1, deck 2]), what the Cue Editor does with
 * it (none: not in The Crate)]. A key is written as "Cmd+Shift+Left"; "a|b" is either key. On Windows ⌘ is Ctrl.
 * Read by the Cue Editor (cueeditor.js: its keys) and the Shortcuts page (/keys).
 */
(() => {
  const range = (fn, keys1, keys2, act) => keys1.map((k, i) => [fn(i), keys2 ? [k, keys2[i]] : k, act ? act(i) : undefined]);
  const ABCD = 'ABCD';
  const P1 = [
    ['Browse', 'Load to deck', ['Shift+Left', 'Shift+Right'], 'load'],
    ['Browse', 'Instant doubles', ['Cmd+Shift+Left', 'Cmd+Shift+Right'], 'double'],
    ['Browse', 'Undo track load', 'Cmd+Z', 'unload'],
    ['Browse', 'Locate the track on the deck', 'Cmd+L', 'locate'],
    ['Browse', 'Switch to Tag List', 'Cmd+Shift+L'],
    ['Browse', 'Information window', 'Cmd+I'],
    ['Browse', 'Show split screen', '`'],
    ['Browse', 'Display in bold', 'Cmd+B'],
    ['Deck', 'Play / pause', ['Z', 'N'], 'play'],
    ['Deck', 'Cue', ['A', 'H'], 'cue'],
    ['Deck', 'Back to the start of the track', ['Shift+A', 'Shift+H'], 'start'],
    ['Deck', 'Jump forward', ['Cmd+T', 'Cmd+P'], 'jump:1'],
    ['Deck', 'Jump back', ['Cmd+R', 'Cmd+O'], 'jump:-1'],
    ['Deck', 'Next track', ['Opt+A', 'Opt+H'], 'track:1'],
    ['Deck', 'Previous track', ['Opt+Q', 'Opt+Y'], 'track:-1'],
    ['Deck', 'Slip reverse', ['S', 'J']],
    ['Tempo and sync', 'Beat sync', ['Q', 'Y'], 'sync'],
    ['Tempo and sync', 'Beat sync master', ['Shift+Q', 'Shift+Y'], 'master'],
    ['Tempo and sync', 'Pitch bend +', ['E', 'I'], 'bend:1'],
    ['Tempo and sync', 'Pitch bend −', ['W', 'U'], 'bend:-1'],
    ['Tempo and sync', 'Tempo up', ['Shift+E', 'Shift+I'], 'tempo:1'],
    ['Tempo and sync', 'Tempo down', ['Shift+W', 'Shift+U'], 'tempo:-1'],
    ['Tempo and sync', 'Master tempo', ['Shift+5', 'Shift+O']],
    ...range(i => 'Hot cue ' + ABCD[i], ['1', '2', '3', '4'], ['6', '7', '8', '9'], i => 'hot:' + i).map(r => ['Hot cues', ...r]),
    ...range(i => 'Clear hot cue ' + ABCD[i], ['Cmd+Shift+1', 'Cmd+Shift+2', 'Cmd+Shift+3', 'Cmd+Shift+4'], ['Cmd+Shift+6', 'Cmd+Shift+7', 'Cmd+Shift+8', 'Cmd+Shift+9'], i => 'clear:' + i).map(r => ['Hot cues', ...r]),
    ['Memory cues', 'Set memory cue', ['Shift+T', 'Shift+P'], 'mset'],
    ['Memory cues', 'Delete memory cue', ['Shift+R', 'Shift+O'], 'mdel'],
    ['Memory cues', 'Next memory cue', ['T', 'P'], 'mcall:1'],
    ['Memory cues', 'Previous memory cue', ['R', 'O'], 'mcall:-1'],
    ['Loops', 'Loop in', ['D', 'K'], 'in'],
    ['Loops', 'Loop out', ['F', 'L'], 'out'],
    ['Loops', 'Exit / reloop', ['G', ';'], 'reloop'],
    ['Loops', 'Auto beat loop on / off', ['Shift+F', 'Shift+L'], 'auto'],
    ['Loops', 'Halve the loop', ['Shift+D', 'Shift+K'], 'half'],
    ['Loops', 'Double the loop', ['Shift+G', 'Shift+;'], 'twice'],
    ...range(i => ['1/2', '1', '2', '4', '8'][i] + ' beat loop', ['Cmd+1', 'Cmd+2', 'Cmd+3', 'Cmd+4', 'Cmd+5'], ['Cmd+6', 'Cmd+7', 'Cmd+8', 'Cmd+9', 'Cmd+0'],
      i => 'beats:' + [0.5, 1, 2, 4, 8][i]).map(r => ['Loops', ...r]),
    ['Beat grid', 'Show the grid panel', ['Opt+G', 'Opt+;'], 'grid'],
    ['Beat grid', 'Beat grid to the playhead', ['Opt+3', 'Opt+8'], 'gdown'],
    ['Beat grid', 'Fine shift the grid right', ['Opt+4', 'Opt+9'], 'gshift:1'],
    ['Beat grid', 'Fine shift the grid left', ['Opt+2', 'Opt+7'], 'gshift:-1'],
    ['Beat grid', 'Expand the beat intervals', ['Opt+E', 'Opt+I'], 'gwide:-1'],
    ['Beat grid', 'Shrink the beat intervals', ['Opt+W', 'Opt+U'], 'gwide:1'],
    ['Beat grid', 'Metronome volume', ['Opt+1', 'Opt+6']],
    ['Zoom', 'Zoom in', '=|Shift+-', 'zoom:1'],
    ['Zoom', 'Zoom out', '-', 'zoom:-1'],
    ['Zoom', 'Reset the zoom', 'Shift+=', 'zoom:0'],
    ['Sampler', 'Play slots 1–4', 'X|C|V|B'],
    ['Sampler', 'Play slots 9–12', 'M|,|.|/'],
    ['Sampler', 'Pause slots 1–4', 'Shift+X|Shift+C|Shift+V|Shift+B'],
    ['Sampler', 'Pause slots 9–12', 'Shift+M|Shift+,|Shift+.|Shift+/'],
    ['Sequences', 'Play the sequence', ['Cmd+Q', 'Cmd+Y']],
    ['Sequences', 'Previous sequence', ['Cmd+S', 'Cmd+J']],
    ['Sequences', 'Next sequence', ['Cmd+D', 'Cmd+K']],
    ['Recording', 'Start / pause recording', 'Cmd+Return'],
    ['General', 'Search the collection', 'Ctrl+F', 'find'],
    ['View', 'Toggle the layout', 'Space'],
    ['Playlist', 'New playlist', 'Cmd+N'],
  ];
  const P2 = [
    ['Browse', 'Load to the left / right deck', ['Shift+Left', 'Shift+Right']],
    ['Browse', 'Instant doubles', ['Cmd+Shift+Left', 'Cmd+Shift+Right']],
    ['Browse', 'Undo track load', 'Cmd+Z'],
    ['Deck', 'Play / pause', ['W', 'S']],
    ['Deck', 'Cue', ['I', 'K']],
    ['Deck', 'Reverse', ['Q', 'A']],
    ['Deck', 'Slip reverse', ['U', 'J']],
    ['Deck', 'Next track', ['Opt+W', 'Opt+S']],
    ['Deck', 'Previous track', ['Opt+Q', 'Opt+A']],
    ['Deck', 'Time mode ABS / REL / INT / THR', ['F1|F2|F3|F4', 'F6|F7|F8|F9']],
    ['Tempo and sync', 'Master tempo', ['F5', 'F10']],
    ['Tempo and sync', 'Pitch bend +', ['Y', 'H']],
    ['Tempo and sync', 'Pitch bend −', ['T', 'G']],
    ['Tempo and sync', 'Tempo up (small)', ['R', 'F']],
    ['Tempo and sync', 'Tempo down (small)', ['E', 'D']],
    ['Hot cues', 'Hot cue A–E', ['1|2|3|4|5', '6|7|8|9|0']],
    ['Hot cues', 'Clear hot cue A–E', ['Cmd+Shift+1|Cmd+Shift+2|Cmd+Shift+3|Cmd+Shift+4|Cmd+Shift+5', 'Cmd+Shift+6|Cmd+Shift+7|Cmd+Shift+8|Cmd+Shift+9|Cmd+Shift+0']],
    ['Loops', 'Loop in', ['O', 'L']],
    ['Loops', 'Loop out', ['P', ';']],
    ['Loops', 'Exit / reloop', ['Opt+@', 'Opt+:']],
    ['Loops', '1/8, 1/4, 1/2, 1, 2 beat loop', ['Opt+1|Opt+2|Opt+3|Opt+4|Opt+5', 'Opt+6|Opt+7|Opt+8|Opt+9|Opt+0']],
    ['Beat grid', 'Halve the BPM', 'Opt+Down'],
    ['Beat grid', 'Double the BPM', 'Opt+Up'],
    ['Beat grid', 'Show the grid panel', 'Opt+Space'],
    ['Zoom', 'Zoom in', 'Shift+-'],
    ['Zoom', 'Zoom out', '-'],
    ['Sampler', 'Play slots 1–6', 'Z|X|C|V|B|N'],
    ['Sampler', 'Pause slots 1–6', 'Opt+Z|Opt+X|Opt+C|Opt+V|Opt+B|Opt+N'],
    ['Recording', 'Start / pause recording', 'Cmd+N'],
    ['General', 'Search the collection', 'Ctrl+F'],
    ['General', 'Quit', 'Esc'],
    ['General', 'Show in Finder', 'Cmd+R'],
    ['View', 'Toggle the layout', 'Space'],
  ];
  // The keys the browser or the Mac keeps for itself: a page never gets them (Chrome's reserved keys; the Mac's
  // screenshots)
  const KEPT = { 'Cmd+T': 'browser', 'Cmd+N': 'browser', 'Cmd+W': 'browser', 'Cmd+Q': 'browser', 'Cmd+Shift+3': 'Mac', 'Cmd+Shift+4': 'Mac' };
  const NAMED = { Left: 'ArrowLeft', Right: 'ArrowRight', Up: 'ArrowUp', Down: 'ArrowDown', Space: 'Space', Return: 'Enter', Esc: 'Escape',
    '=': 'Equal', '-': 'Minus', '`': 'Backquote', ';': 'Semicolon', ',': 'Comma', '.': 'Period', '/': 'Slash', '@': 'BracketLeft', ':': 'Quote' };
  const SHOW = { Left: '←', Right: '→', Up: '↑', Down: '↓', Return: '↩' };
  const mac = typeof navigator === 'undefined' || /Mac|iP/.test(navigator.platform || navigator.userAgent || '');
  // "Cmd+Shift+Left" → the physical key (KeyboardEvent.code, so a Mac's ⌥ letters still match) and its modifiers
  function parse(spec) {
    const p = spec.split('+'), k = p.pop() || '+', m = new Set(p);
    const code = NAMED[k] || (/^[A-Z]$/.test(k) ? 'Key' + k : /^[0-9]$/.test(k) ? 'Digit' + k : /^F\d+$/.test(k) ? k : null);
    return { code, shift: m.has('Shift'), cmd: m.has('Cmd'), alt: m.has('Opt'), ctrl: m.has('Ctrl') };
  }
  // one id for a key as written and for a key pressed (on Windows rekordbox's ⌘ is Ctrl)
  const id = k => [k.code, +!!k.shift, +!!(mac ? k.cmd : 0), +!!k.alt, +!!(mac ? k.ctrl : k.cmd || k.ctrl)].join('|');
  const pressed = e => id({ code: e.code, shift: e.shiftKey, cmd: e.metaKey, alt: e.altKey, ctrl: e.ctrlKey });
  function label(spec) {
    return spec.split('|').map(one => { const p = one.split('+'), k = p.pop() || '+', m = new Set(p);
      const mods = mac ? (m.has('Ctrl') ? '⌃' : '') + (m.has('Opt') ? '⌥' : '') + (m.has('Shift') ? '⇧' : '') + (m.has('Cmd') ? '⌘' : '')
        : (m.has('Cmd') || m.has('Ctrl') ? 'Ctrl+' : '') + (m.has('Opt') ? 'Alt+' : '') + (m.has('Shift') ? 'Shift+' : '');
      return mods + (SHOW[k] || k); }).join(' ');
  }
  const kept = spec => KEPT[spec] || null;
  const rows = list => list.map(([g, f, k, a]) => ({ g, f, k, a: a || null }));
  window.crateKeys = { P1: rows(P1), P2: rows(P2), parse, id, pressed, label, kept, mac };
})();
