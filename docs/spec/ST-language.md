# ST-language Specification

**Version 2.14** · Reference implementation: the `st_language` Python
library (this repository) · Italian version: [ST-language.it.md](ST-language.it.md)

© 2026 Sergio Scolaro. This specification is licensed under the
[Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/)
license (CC BY 4.0): you may copy, translate and adapt it, also
commercially, as long as you credit the source. The reference
implementation is free software under the GPL-3.0-or-later.

---

## 1. Introduction

ST-language (SoundText Language) is a plain-text notation for music:
melodies, abstract chords, drums, dynamics, tempo changes, several voices
and lyrics, written as a sequence of short tokens.

```
// Verse
4: Am | F | C | G |            // one chord per bar
8: e*5 d*5 c*5 d*5 2e*5 2e*5 |
"Ma- ry had a lit- tle lamb"
```

This document defines:

- the **notation** of a single part (a *track text*): how text becomes a
  list of timed musical events (sections 2-11);
- the **song file** format `.st`, which puts several tracks, patterns,
  tempo and meter together (section 12);
- how events map to **MIDI** (section 13, informative);
- the **conformance suite** (section 14).

### 1.1 Conformance

The key words MUST, MUST NOT, SHOULD and MAY are to be interpreted as in
RFC 2119. A conforming **parser** turns every valid track text into the
events of section 11 (the same kinds, times, durations, pitches and
velocities as the reference implementation, compared with a tolerance of
10⁻⁹ beats) and rejects every invalid one (section 10). A conforming
**song reader** also reads the `.st` format of section 12. Error message
texts are not normative.

### 1.2 Units

Time is measured in **beats**: one beat is a quarter note. A conforming
parser MUST compute positions with **exact rational arithmetic** (or
equivalent): triplets accumulate thirds of a beat, and floating-point
error would move later events across bar lines.

---

## 2. Lexical structure

A track text is a Unicode string. Line breaks are whitespace, with one
exception: they end comments.

### 2.1 Comments

`//` starts a **comment** that extends to the end of the line (excluding
the line break). A `//` inside a lyric string (`"..."`, section 8.5) on
the same line does not start a comment. Comments are removed before
tokenization; implementations SHOULD replace them with spaces so that
character positions stay the same as in the original text.

### 2.2 Tokens

After comments are removed, the text is split into **tokens** from left
to right; whitespace separates tokens and is otherwise ignored. At each
position, the first matching rule applies:

1. `|` is a token by itself (bar check, section 8.6), together with
   what immediately follows it in `|:` (repeat start), `||` (double bar)
   and `|N.` with N a digit 1-9 (repeat ending, section 8.7). A `:`
   immediately before `|` starts a `:|` token (repeat end), extended to
   `:|N.` by an ending number; a plain token never contains `:|`.
   `$"` starts a **text indication** token that ends at the next `"`
   (section 8.8).
2. `"` starts a **lyric** token that ends at the next `"`. A lyric with
   no closing quote is an error.
3. Optional digits followed by `[` start a **block** token that ends at
   the first following `]` (blocks do not nest); a `'` immediately after
   the `]` extends the token with a note value (`[c e g]'2`), and a
   single `<` or `>` immediately after the `]` extends it with a hairpin
   (`[c e g]<`), then a `~` with a tie and a `(` or `)` with a slur mark
   (`[c e g]~`, `[c e g](`). No `]` is an error.
4. Optional digits followed by `&"` start a **MIDI reference** token:
   the file name runs to the next `"` (it may contain spaces), and a
   `+` or `-` followed by digits right after the closing quote extends
   the token with a transposition (`&"Blues/bass line"-2`). No closing
   quote is an error.
5. Optional digits followed by `(` start a **group** token that ends at
   the matching `)`; parentheses nest, and parentheses inside lyric
   strings do not count. No matching `)` is an error.
6. `{` starts a **voice block** token that ends at the matching `}`
   (same rules as groups). No matching `}` is an error.
7. Otherwise a **plain** token runs until whitespace, `|` or `"`. So
   `d*4|` is two tokens (`d*4`, `|`) and `c"la"` is two tokens (`c`,
   `"la"`).

Group and voice-block tokens keep their content as text; it is tokenized
again, with the same rules, when the group or block is interpreted.

---

## 3. Grammar

The grammar of each kind of token (EBNF; `digit` is 0-9, `letter` is
A-Z or a-z, `word` is one or more letters, digits or `_`):

```ebnf
token        = grid | velocity | tempo | ramp | control | swing | shift | anchor
             | transpose | reset
             | pitch-mode | key-mode | sustain
             | bar-check | repeat | text | harmony | navigation | lyric
             | pattern-ref | midi-ref | group | voices | sounding ;

grid         = number [ tuplet ] ":" ;                          (* 4:  8T:  8D: *)
tuplet       = "T" | "Q" | "S" | "D" ;
velocity     = ( number | dynamic ) "@" ;                       (* 100@  mf@ *)
dynamic      = "pppp" | "ppp" | "pp" | "p" | "mp" | "mf" | "f" | "ff" | "fff" | "ffff" ;
tempo        = "tempo=" number [ "." digit { digit } ]
               [ "'" note-number [ "." [ "." ] ] ] ;           (* tempo=120  tempo=72.5  tempo=60'4. *)
ramp         = ( ">>" | "<<" ) [ curve ] ;                       (* >>  >>exp *)
curve        = "lin" | "exp" | "log" | "s" ;
control      = control-name "=" [ "-" ] number [ "." digit { digit } ] ;
control-name = "vol" | "expr" | "pan" | "mod" | "rev" | "cho" | "bend"
             | "tune" | "cc" number ;                         (* vol=80  cc74=30 *)
swing        = "swing" [ "16" ] "=" number ;                    (* swing=66 *)
shift        = "shift=" [ "-" ] number ;                        (* shift=-15 *)
anchor       = "bar=" number ;                                  (* bar=29 *)
transpose    = "transpose=" [ "-" ] number ;                    (* transpose=-3 *)
reset        = "reset:" ;
pitch-mode   = "rel:" | "abs:" ;
key-mode     = "key=" ( root [ "m" ] | "off" ) ;                (* key=G  key=Dm *)
sustain      = "SON" | "SOFF" ;
bar-check    = "|" ;
repeat       = "|:" | ":|" | "||" | "|" digit "." | ":|" digit "." ;   (* |: :| |1. *)
text         = '$"' { any character except '"' } '"' ;          (* $"rit." *)
harmony      = "$" root quality [ "/" bass ] ;                  (* $Am7  $G7/B *)
navigation   = "$segno" | "$coda" | "$tocoda" | "$fine" | "$dc" | "$ds" ;
lyric        = '"' [ verse ":" ] { any character except '"' } '"' ;   (* "la la"  "2: lo lo" *)
verse        = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" ;
pattern-ref  = [ number ] "%" word [ ( "+" | "-" ) number ] ;      (* %Riff  3%Riff  %Riff+7 *)
midi-ref     = [ number ] "&" '"' file-name '"' [ ( "+" | "-" ) number ] ;
                                                  (* &"Riff"  2&"Blues/bass line"-12 *)
file-name    = any character except '"' , { any character except '"' } ;
group        = [ number ] "(" { token } ")" ;                   (* 4(c d) *)
voices       = "{" voice { ";" voice } "}" ;                    (* { c d ; 2e } *)
voice        = { token } ;

sounding     = ( note | chord | percussion | rest | block | slide ) [ value ]
               { mark } [ hairpin ] [ "~" ] [ "(" | ")" ] ;
mark         = "$" ( "accent" | "marcato" | "tenuto" | "fermata" | "tr"
                     | "mordent" | "turn" | "arp" | "staccatissimo"
                     | "sfz" | "fp" | "trem" | "harmonic" ) ;      (* c$tr *)
hairpin      = "<" | ">" ;                                      (* 2c<  c'2> *)
note         = [ number ] pitch [ octave ] [ modifier ] ;
pitch        = "a" | "b" | "c" | "d" | "e" | "f" | "g" , [ accidental ] ;
accidental   = "#" | "b" | "♭" | "n" | "♮" ;
octave       = "*" number | "*" "+" { "+" } | "*" "-" { "-" } ;
modifier     = "!" | "x" | "_" ;
chord        = [ number ] root quality [ "." style ] [ "/" bass ]
               [ "*" number ] [ modifier ] ;
root         = "A" | "B" | "C" | "D" | "E" | "F" | "G" , [ accidental ] ;
bass         = root ;
quality      = (* one of the qualities of section 9.1 *) ;
style        = (* one of the voicing styles of section 9.3 *) ;
percussion   = [ number ] drum-name ;                           (* section 9.5 *)
rest         = [ number ] "r" ;
block        = [ number ] "[" atom { atom } "]" ;
atom         = note | chord | percussion ;
slide        = slide-point ">" slide-point { ">" slide-point } ;
slide-point  = [ number ] pitch [ octave ] ;
value        = "'" ( note-number [ tuplet ] [ "." [ "." ] ] | "g" | "G" )
               [ modifier ] ;                                   (* c'8.  c'8T  d'g *)
note-number  = "1" | "2" | "4" | "8" | "16" | "32" | "64" | "128" ;
number       = digit { digit } ;
```

Notes on the grammar:

- The **value** may come before or after the modifier: `c'8!` and `c!'8`
  are the same token meaning. It cannot follow a grid, velocity or other
  state command.
- At the end of a sounding token come, in this order, the **marks**
  (section 6.11), the **hairpin** (`c'2!<`, `2c*4>`), the **tie** `~`
  (section 6.9) and the **slur** mark `(` or `)` (section 6.10):
  `c'2$accent<~(`. A token ending in `<<` or `>>` is
  never a hairpin. A `(` at the end of a sounding token is not a group:
  groups start with `(` or with digits followed by `(`.
- In a **chord**, the quality is the *shortest* string that lets the
  rest of the token match, so a final `x` is the mute modifier
  (`Cmaj7x`). After a voicing style, a final `x` is the modifier if the
  style without it exists and the style with it does not (`C.drop2x`
  is `drop2` muted, `C.hendrix` is the `hendrix` style).
- After `/` comes an alternate **bass** (`C/E`); the octave is always
  written with `*` (`C7*3`, `C/E*3`).
- Lowercase letters a-g are notes; a lowercase word that is not a note,
  a rest or a command is a **percussion** name and MUST be one of the
  names of section 9.5.
- Inside a block, atoms are separated by whitespace and MUST NOT
  contain `|`, values or nested blocks.
- A `;` outside a voice block is not part of any token rule and makes
  the token invalid.
- A token `$` followed by a lowercase name is a navigation sign (section
  8.11) when it stands alone, a mark (section 6.11) at the end of a
  sounding token; `$` followed by an uppercase letter A-G is a chord
  symbol (section 8.10).

---

## 4. Time and state

A track is interpreted **left to right** with a *cursor* (the current
time, starting at 0) and a **current state**:

| State | Initial value | Changed by |
| --- | --- | --- |
| grid unit | 1 beat (as after `4:`) | grid tokens |
| velocity | 80 | velocity tokens |
| automation values | `vol` 100, `expr` 127, `pan` 0, `mod` 0, `rev` 0, `cho` 0, `bend` 0, `tune` 0, `ccN` 0 | control tokens (section 7.5) |
| swing | off | swing tokens (section 7.6) |
| shift | 0 ms | `shift=` (section 7.7) |
| transposition | 0 semitones | `transpose=`, `%Name+N` (section 7.8) |
| pitch mode | `abs:` | `rel:` / `abs:` (section 5) |
| key | none (`key=off`) | `key=` (section 5) |
| default octave | given by the instrument (4 if none) | — |

**Grid.** `N:` sets the unit to 4/N beats: `4:` quarter note, `8:`
eighth, `16:` sixteenth, `2:` half, `1:` whole; any positive N is
allowed (`12:` is a triplet eighth). A letter after N makes a **tuplet**
grid: `T` multiplies the unit by 2/3 (triplets), `Q` by 4/5
(quintuplets), `S` by 4/7 (septuplets), `D` by 3/2 (duplets: two notes
in the time of three, as in 6/8). `N` MUST be positive.

**Duration.** A sounding token lasts `multiplier × unit`, where the
multiplier is the leading number (1 if absent) and the unit is the grid
unit, or the **note value** if the token has one (section 6.6). The
cursor then advances by the duration. State commands, bar checks and
lyrics take no time.

**Inheritance.** Where each part of the text starts its state, and where
the changes made inside it end:

| Context | Starts with | Changes made inside it |
| --- | --- | --- |
| repeat group `N(...)` | the current state | carry on after it (the group is written out) |
| pattern `%Name`, MIDI reference `&"Name"` | the current state, except: pitch mode `abs:`, no key, previous note reset (section 8.2); transposition = the current one plus the `+N`/`-N` of the reference | pitch mode, key, previous note and `transpose=` end with the reference; grid, velocity, automations, swing and shift carry on after it |
| voice block `{ ; }` | each voice: the current state | stay in the voice; after the block the state is the one before it |
| box (song file, section 12.4) | the initial state, through `reset:`; automation values carry on from the previous box | end with the box |
| `reset:` | — | grid, velocity, swing, shift, transposition (`transpose=`), pitch mode, key and previous note back to their initial values (section 7.9) |

---

## 5. Pitch

A note is a letter `a`-`g` with an optional accidental: `#` or `♯` (sharp),
`b` or `♭` (flat), `n` or `♮` (natural).
`b` alone is the note B; `bb` is B-flat.

**Accidental symbols** (2.13). `#` and `♯` mean the same, and so do `b`
and `♭`, everywhere an accidental is written: notes, chords (root and
bass after `/`), `key=`, harmony symbols (`$Bb7`) and `Tonalita:`. A
text can be rewritten from one form to the other without changing how it
sounds; an accidental inside a chord quality (`C7#9`, `Cm7b5`) is an
extension, not a note, and stays as written. A file that uses `♯`
declares `ST: 2.13`; `♭` was already read by every version.

**Key.** `key=K` (K a key as in `key=G`, `key=Bb`, `key=F#m`) gives
every following note **without** an accidental the accidental of K:
with `key=G`, `f` is F-sharp; with `key=Dm`, `b` is B-flat. An explicit
accidental applies to its note only (there is no carrying through the
bar); `n` or `♮` cancels the key's accidental (`fn` is F with
`key=G`). `key=off` (the initial state) gives no accidentals. The
signature of K is a number n: for the letter F −1, C 0, G 1, D 2, A 3,
E 4, B 5, plus 7 for `#`, minus 7 for a flat, minus 3 for `m`. With
n > 0 the first n letters of F C G D A E B are sharp, with n < 0 the
first −n letters of B E A D G C F are flat; |n| > 7 is an error. The key does not apply to chords,
whose symbols are absolute.

**Octave.** `*n` gives the octave explicitly: `c*4` is middle C. Without
it the octave depends on the **pitch mode**:

- `abs:` (absolute, the initial state): the instrument's default
  octave. `*+` and `*-` are errors.
- `rel:` (relative): the octave that puts the note **nearest** to the
  previous one counting letters, that is at most a fourth above or below
  (from `b`, `c` goes up; from `c`, `g` goes down); each `+` of `*+`, `*++`... then raises
  the note by an octave and each `-` of `*-`, `*--`... lowers it. The previous note is the
  last note or slide tap read, explicit octaves included; after a block
  `[...]` it is the block's first note; chords and percussion do not
  count. The previous note is taken as written, before any transposition
  (section 7.8). `rel:` starts from c in the default octave (so the first note is
  the one nearest to it).

`rel:` and `abs:` may appear anywhere; each `rel:` starts again from c
in the default octave. The MIDI note number is

```
midi = (octave + 1) × 12 + pc(letter) + alteration
pc: c=0 d=2 e=4 f=5 g=7 a=9 b=11      alteration: # = +1, flat = -1
```

without wrapping: `cb*4` is B3 (59) and `b#*4` is C5 (72). A note whose
MIDI number falls outside 0-127 is an error (the highest note is `g*9`).

---

## 6. Sounding tokens

Every sounding token produces one **event** at the cursor, with the
current velocity, and advances the cursor by its duration.

### 6.1 Notes

`c`, `f#*5`, `2eb`: a single pitch (event kind `note`).

### 6.2 Chords

`C`, `Am7`, `G7/B*3`, `Cmaj7.drop2`: an abstract chord (kind `chord`)
with its symbol (root + quality), optional voicing style, optional bass
and octave. How the chord becomes notes is described in section 9.

### 6.3 Percussion

`kick`, `2snare`: a drum sound (kind `percussion`) from the table of
section 9.5. Every name also has one or two abbreviations (`bd`, `hh`,
`sn`; section 9.5), which are read as the long name: events and exports
always carry the long name.

### 6.4 Rests

`r`, `3r`: silence (kind `rest`).

### 6.5 Blocks

`[c*4 e*4 g*4]`, `2[kick hihat]`, `[C e*5]`: notes, chords and drums
that start and end together (kind `block`). The duration is given by
the block's multiplier (and value), not by the atoms; multipliers inside
atoms are ignored.

### 6.6 Note values

A value after `'` gives the duration directly instead of the grid unit:
the number is the note (1 whole = 4 beats, 2 half, 4 quarter, 8 eighth,
16, 32, 64, 128), a tuplet letter scales it like a tuplet grid, and one or
two dots multiply it by 3/2 or 7/4:

| Token | Beats |
| --- | --- |
| `c'4` | 1 |
| `c'8.` | 3/4 |
| `c'2..` | 7/2 |
| `c'8T` | 1/3 |
| `c'8D` | 3/4 |
| `2c'8` | 1 |

The value applies **only to that token**: the grid does not change. It
works with notes, chords, blocks, rests, percussion and slides. The
values `'g` and `'G` are grace notes (section 6.12).

### 6.7 Articulation

A final `!` (staccato), `x` (mute) or `_` (legato) on a note or chord
sets the event's articulation. It does not change the duration of the
event (the time it occupies); see section 13 for how it sounds.

### 6.8 Slides

`c*4>d*4` (kind `slide`): a continuous glide through two or more pitches
(*taps*). Let the taps be p₁…pₙ with optional multipliers m₁…mₙ. There
are n segments:

- for i < n, segment i is the glide from tap i to tap i+1 and lasts
  `(mᵢ or 1) × unit`;
- segment n is the hold on the final pitch and lasts `(mₙ or 0) × unit`.

So `c*4>d*4` lasts one unit like a note, `c*4>d*4>c*4` (bend and release)
two, `2c*4>3d*4` glides for 2 units and holds for 3. A slide whose total
duration is 0 is an error.

The event carries the first pitch, the following taps and the segment
durations.

### 6.9 Ties

A `~` at the end of a note, chord or block **ties** it to the next
sounding token, which MUST be the same note (the same MIDI pitch, so
`c#~ db` is allowed), the same chord (symbol, octave, style, bass) or the
same block (the same atoms in any order). The two make **one** event:
the start of the first, the sum of the durations, the articulation of
the last part if it has one. Bar checks, comments, lyrics and state
commands may stand between them (they apply as usual, but the tied event
keeps its velocity); `c~ | c` is the usual way to hold a note across a
bar line. A chain `c~ c~ c` ties three parts.

It is an error to tie a rest, a percussion or a slide, to tie to a
different note or to a rest, to leave a tie with no following note, or
to have a voice block between the two parts.

### 6.10 Slurs

A `(` at the end of a sounding token opens a **slur** on it, a `)` at
the end of a later one closes it: `c( d e f)`. Every note, chord, block
or slide from the opening to the closing gets the field `slur`: `start`
on the first, `stop` on the last, `continue` on the others (rests and
percussion in between are not part of it; a tied event counts once). A
slur MUST contain at least two events, slurs do not nest, and a slur
MUST be closed in the same track text or voice where it is opened, with
no voice block in between. Slurred events without their own articulation
sound legato (section 13), except the last one.

Inside a group the parentheses of slurs are part of the group's
balanced parentheses: `2(c( d) e)` repeats a slurred pair.

### 6.11 Marks

A `$name` at the end of a sounding token (after the value) adds a
**mark**; several marks may follow each other (`c$accent$tenuto`). The
event gets the field `decorations` with the names in the order written
(a tied event collects the marks of all its parts, once each):

| Mark | Meaning | Sound (section 13) |
| --- | --- | --- |
| `$accent` | accent | louder |
| `$marcato` | strong accent | louder still |
| `$tenuto` | tenuto | as written |
| `$fermata` | fermata (also on a rest) | the whole song waits: double length |
| `$tr` | trill | alternates the note and the next one above in the key |
| `$mordent` | mordent | note, the one below in the key, note |
| `$turn` | turn | above, note, below, note |
| `$arp` | arpeggio (rolled chord) | the notes of a chord or block enter one after the other, from the lowest |
| `$staccatissimo` | staccatissimo | very short (a quarter of the length) |
| `$sfz` | sforzando | louder than `$marcato` |
| `$fp` | forte-piano | louder attack, like `$accent` |
| `$trem` | tremolo (on drums: a roll) | the note repeated in 32nd notes |
| `$harmonic` | harmonic | as written |

An unknown name is an error; on a rest only `$fermata` is allowed. The
marks do not change the event's `start`, `duration` and `velocity`.

### 6.12 Grace notes

A note, chord, block or percussion with the value `'g` is an
**acciaccatura**, with `'G` an **appoggiatura**: `d'g c`, `[c e]'G C`,
`snare'g snare` (a flam). A grace note takes **no written time**: its
event has `duration` 0, starts at the cursor and has the field `grace`
(`acciaccatura` or `appoggiatura`); the cursor does not move. Several
grace notes may precede the same note (`c'g d'g e`). It is sounded just
before the note that follows (section 13).

A grace note MUST be followed by the note, chord, block or percussion it
decorates: before a rest, a voice block or the end of the text it is an
error, as are a tie or a hairpin on it, a tie that reaches it, and a
grace value on a rest or a slide. A slur may start on a grace note
(`d'g( c)`). Grace notes do not take syllables (section 8.5), and a
velocity ramp (section 7.3) does not count them.

---

## 7. State commands

### 7.1 Velocity and dynamics

`N@` sets the velocity (1-127; outside is an error). Classical dynamics
are fixed velocities:

| pppp | ppp | pp | p | mp | mf | f | ff | fff | ffff |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 23 | 36 | 49 | 62 | 75 | 88 | 101 | 114 | 127 |

### 7.2 Tempo

`tempo=N` sets the tempo (beats per minute, 1-999; outside is an error)
from the cursor on. It produces
an event of kind `tempo_marker` with `bpm` = N. Tempo is global: a
marker in any track changes the tempo of the whole song.

N may have decimals (`tempo=72.5`). A note value after it gives the note
that is counted: `tempo=60'4.` is 60 dotted quarters per minute, `tempo=40'2`
40 half notes (the value is a note number with optional dots, no tuplet
letter). `bpm` is always in quarter notes per minute (`tempo=60'4.` gives
90) and MUST be within 1-999; the event also gets the field `beat_unit`
with the value as written (`4.`), for the score. `bpm` is an integer when
it is one.

### 7.3 Ramps

`>>` or `<<` (both mean the same; the direction comes from the values)
opens a **ramp**. The last state command before it MUST be a velocity,
a tempo or a control command (sounding tokens may stand in between, a
grid command may not), otherwise it is an error. A velocity or tempo
ramp closes at the next command **of the same kind** (grid commands
inside the ramp do not close it), and MUST be closed before a velocity
or tempo command of the other kind and before the end of the track.
Control ramps are described in section 7.5.

An optional **curve** after the arrows gives the shape f(x) of the
ramp, for x from 0 (start) to 1 (end):

| Curve | f(x) | Use |
| --- | --- | --- |
| `lin` (default) | x | even change |
| `exp` | x² | starts slowly, then speeds up (volume fades) |
| `log` | 1 − (1 − x)² | starts fast, then slows down |
| `s` | x² (3 − 2x) | smooth at both ends |

- **Velocity ramp** (crescendo/diminuendo): let the events produced
  between opening and closing, except `control`, `repeat`, `text` and
  `harmony` events and grace notes, be e₀…eₖ₋₁ (k
  events). Event i gets `round(v₀ + (v₁ - v₀) × f(i / (k-1)))` (with
  k = 1: the end value), where v₀ is the velocity at the opening and v₁
  the closing value, clamped to 1-127.
- **Tempo ramp** (accelerando/rallentando): for each of those events, a
  `tempo_marker` at its start with the interpolated tempo (same
  formula; if the start or the end value has decimals, the result is
  rounded to 2 decimals instead of to an integer). With no events in
  between, a single marker with the end value is placed at the cursor.

### 7.4 Sustain pedal

`SON` and `SOFF` produce events of kind `sustain` (name `on`/`off`) at
the cursor.

### 7.5 Automations

`name=N` sets an **automation value** of the track from the cursor on.
Automations act on the whole instrument (in MIDI, its channel), not on
single notes, and change continuously even during a held note:

| Name | Meaning | Range | Initial |
| --- | --- | --- | --- |
| `vol` | volume | 0-127 | 100 |
| `expr` | expression (volume inside the dynamic) | 0-127 | 127 |
| `pan` | stereo position, −1 left, 0 centre, 1 right | −1..1 | 0 |
| `mod` | modulation (vibrato) | 0-127 | 0 |
| `rev` | reverb send | 0-127 | 0 |
| `cho` | chorus send | 0-127 | 0 |
| `bend` | pitch bend, in semitones | −24..24 | 0 |
| `tune` | tuning of the instrument, in cents | −100..100 | 0 |
| `ccN` | MIDI controller N (0-119), e.g. `cc74` | 0-127 | 0 |

A value outside the range, or `ccN` with N > 119, is an error. `pan` and
`bend` keep their decimals; the other values are rounded to the nearest
integer (`vol=80.6` is 81).

Without a ramp, `name=N` produces a `control` event at the cursor with
`name`, `value` = N and duration 0. A ramp (section 7.3) right after it
opens a **control ramp**: it is closed by the next command with the
**same name**, which produces instead one `control` event from the
opening position to the cursor (duration = the difference), with
`start_value` = the value at the opening, `value` = N and `curve` (the
default is `lin`). If the cursor has not moved, it is a plain value
change (duration 0, no `start_value`). Ramps of different names are
independent and may overlap; velocity and tempo commands do not close
them. A control ramp still open at the end of the track (or of a voice)
is an error.

**Hairpins.** A final `<` on a sounding token is a crescendo on that
event, `>` a diminuendo, made with the expression. Let E be the current
`expr` value, H = round(E / 2), s and d the start and duration of the
event. A hairpin produces, after the event:

1. a `control` event `expr` at s, duration d, `start_value` H and
   `value` E for `<` (E then H for `>`), curve `lin`;
2. a `control` event `expr` at s + d, duration 0, `value` E (the
   expression returns to its value).

A hairpin inside an open `expr` ramp is an error.

### 7.6 Swing

`swing=N` (N from 50 to 80) swings the eighth notes from the cursor on:
inside every beat, the first half is stretched to N % of the beat and
the second half shrinks to the rest. `swing16=N` does the same with the
sixteenth notes inside every half beat. `swing=50` (or `swing16=50`)
turns swing off. Outside 50-80 is an error.

Swing does not change the events' `start` and `duration` (bar checks and
the score keep the straight rhythm): every sounding event produced while
swing is on gets the field `swing` = [pair, ratio], where *pair* is 1
(eighths) or 0.5 (sixteenths) and *ratio* is N / 100. The sounding time
of an instant t is then, with k = ⌊t / pair⌋ and x = t / pair − k:

    k + 2·ratio·x                       if x ≤ 1/2
    k + ratio + 2·(1 − ratio)·(x − 1/2)  otherwise

all multiplied by *pair*; it is applied to the start and to the end of
each event (section 13). A voice block inherits the swing in force.

### 7.7 Micro-timing

`shift=N` (N from −500 to 500, an integer) plays the following sounding
events N **milliseconds** later (N > 0) or earlier (N < 0) than written,
without changing the written rhythm; `shift=0` plays them on time again.
Outside −500..500, or a number with decimals, is an error.

Like swing, the shift does not change `start` and `duration` (bar checks
and the score keep the written rhythm): every sounding event produced
while the shift is not 0 gets the field `shift` = N. The player moves
the whole event (start and end) by N ms, converted into beats with the
tempo in force at the event's sounding start (after swing), and never
before the start of the song. A voice block inherits the shift in force.

`shift=` is meant for a feel (a snare a little behind the beat, a bass
pushing ahead) and for aligning a part with a recording; for written
rhythms use note values, tuplets and swing.

### 7.8 Transposition

`transpose=N` (N an integer from −60 to 60) makes the following **notes,
chords, slides and blocks** sound N semitones higher (N > 0) or lower
(N < 0) than written; `transpose=0` returns to the written pitch. The
events carry the transposed pitch: `letter` and `octave` of a note, the
root `symbol`, `bass` and `octave` of a chord, the points of a slide and
the items of a block. Percussion, rests and everything that is not a
pitch are not affected. Relative octaves (`rel:`, section 5) are read on
the written notes and the transposition is applied afterwards, and a
voice block inherits the transposition in force.

**Spelling.** If a key is in force (`key=K`), the transposed notes are
spelled in the transposed key: `key=G` and `transpose=2` give A major, so
a written F♯ becomes G♯ and a G becomes A; a key with flats gives flats.
Without a key, a transposed note takes a flat if the written note had a
flat and a sharp otherwise. A chord root and bass follow the same rule.
A chord whose root passes the C changes octave (`B` +1 is `C` one octave
higher), so a transposition of 12 raises every chord by an octave.

A note or a chord that the transposition takes outside MIDI 0-127, or an
N outside −60..60, is an error.

**Patterns.** `%Name+N` and `%Name-N` (and `K%Name+N`) read the pattern
transposed by N semitones **in addition to** the transposition in force
(section 8.2); the number follows the name with no spaces. The same holds
for the MIDI references of section 8.3 (`&"Name"+7`).

### 7.9 Reset

`reset:` puts back the **initial state** of section 4: grid unit 1 beat,
velocity 80, swing off, shift 0, transposition set by `transpose=` 0,
pitch mode `abs:`, no key, previous note reset. It takes no time and
produces no event. It does **not** change:

- the automation values (section 7.5): they act on the whole channel, and
  setting them back would produce events;
- the transposition that comes from the reference of the pattern that
  contains it (`%Name+N`): inside that pattern the transposition goes
  back to N.

`reset:` while a velocity or tempo ramp is open is an error, and a ramp
cannot follow it directly (section 7.3). It is what a box starts with
(section 12.4), and it is the way to make a text independent of what
comes before it.

---

## 8. Structure

### 8.1 Repeat groups

`N(tokens)` repeats its content N times (1 if no number), as if the
tokens had been written out. Groups can be nested. Groups are expanded
before interpretation, so state set inside a group carries on after it.
With N ≥ 2 the repetitions are marked with `repeat` events as in section
8.7 (`start` before the first, `again` with the pass number before the
others, `end` after the last), so that a score may print them as a
repeat.

### 8.2 Patterns

`%Name` inserts the tokens of the pattern `Name` (defined in the song,
section 12); `N%Name` inserts them N times. Patterns may reference other
patterns; a reference chain deeper than 32 levels (or a cycle) is an
error, as is an undefined pattern. The notes of a pattern are read in
the initial pitch state (`abs:`, no key) whatever the track's mode is,
and after the reference the track's mode, key and previous note are the
ones before it, so a pattern sounds the same in every track.

A pattern starts with the grid unit, velocity, swing and shift in force
at the reference, and **what it writes ends with it** (2.12): after the
reference, and at each repetition of `N%Name`, they are the ones before
it, as in a voice (section 8.4). In `4: %A c`, with `%A` = `8: 100@ d e`,
the `c` is a quarter note at the velocity it had before. Automation
values belong to the whole track and stay as the pattern leaves them.

The **transposition** (section 7.8) is the exception: a pattern is read
at the transposition in force at the reference, plus the number written
after the name (`%Riff+7`, `3%Riff-12`). A `transpose=` inside the
pattern is relative to that reference and ends with it.

### 8.3 MIDI references

`&"Name"` (and `N&"Name"`) inserts tokens converted from a MIDI file of a
library. The file name is always written **in quotes**: it may contain
subfolders, dashes and spaces (`&"Blues/bass-line"`, `&"intro take 2"`),
and nothing outside the quotes is part of it. This is an **optional**
feature of the host application: a parser without a library MUST report
such a reference as an error.

A MIDI reference can be transposed like a pattern: `&"Name"+N` reads the
file N semitones higher, in addition to the transposition in force
(section 7.8), and `&"Name"-N` lower. The tokens of the file are read in
the initial pitch state, like those of a pattern, and the transposition
ends with the reference.

A reference without quotes (`&Name`, the form of the versions before
2.6) is an error. A reader of song files SHOULD convert it when it reads
a file (section 12): `&Name` and `&Name+N` become `&"Name"` and
`&"Name"+N`; for a final `-N` without `+` it applies the 2.5 rule (the
whole name if the library has a file with it, otherwise the name without
`-N` transposed down by N). Since the form without quotes is never valid
text, the conversion never changes the meaning of a valid text.

### 8.4 Voice blocks

`{ v₁ ; v₂ ; … }` contains **voices** that start together at the cursor.
Each voice is a token sequence interpreted on its own:

- it starts with the current grid unit, velocity, swing, shift,
  automation values, pitch mode, key and previous note (and the default octave); state changes inside a voice stay inside it,
  except automation values (section 7.5), which belong to the whole
  track;
- its events start at the block's position; voice k (counting from 1)
  of a block reached in voice v has voice number v + k - 1 (the top level
  is voice 1);
- the block lasts as long as its longest voice; the cursor then advances
  by that amount, and the state after the block is the state before it,
  except that each automation value is the one of the control event,
  in any voice, that ends last (the first voice wins a tie);
- a block with only empty voices is an error.

Voices may contain groups, pattern references, bar checks, lyrics and
other voice blocks. Patterns are expanded inside each voice.

### 8.5 Lyrics

A lyric token `"…"` holds syllables separated by whitespace. They are
assigned, in order, to the **sung events** that precede the token since
the previous lyric token (or the start): notes, chords, slides and blocks
containing at least one note or chord — not rests, not percussion.

- `*` gives no syllable to its event.
- `_` marks the event as a continuation of the previous syllable
  (melisma); the event's `lyric` is `_`.
- A syllable ending with `-` continues the word in the next syllable.
- A lyric token directly attached to a note (`c"la"`) is simply the next
  token: it gets the notes pending since the previous lyric.
- Lyrics inside a group repeat with it.
- The first voice of a voice block shares the pending events with the
  surrounding text: a lyric after the block also covers the first
  voice's events, and a lyric inside the first voice also covers the
  events pending before the block.
- More syllables than pending events is a **warning** (section 10.2);
  the extra syllables are ignored.

Syllables are stored in the event's `lyric` field.

**Verses.** A lyric that starts with a digit 1-9, a colon and a space
belongs to that verse: `"2: Ev- ry where that Ma- ry went"`; without a
number (or with `1:`) it is verse 1, as above. Each verse has its own
pending events: a verse-N lyric takes the sung events since the previous
verse-N lyric (or the start), so the verses can be written one after the
other under the same music. The first voice of a voice block shares them
with the surrounding text, as for verse 1. The syllables of verses 2 and
up go in the event field `verses`, an object from the verse number to the
syllable (`{"2": "lo"}` in the conformance suite); the rules for `*`, `_`
and `-` are the same.

### 8.6 Bar checks

`|` asserts that a bar ends at the cursor. It takes no time and is not
an error when it is wrong: it produces a **warning** (section 10.2).
Inside a block `[...]` it is an error. The repeat tokens of section 8.7
are bar checks too.

### 8.7 Repeats

Repeats are written as on a score and expanded before interpretation,
after patterns and groups:

    |: body :|                           body twice
    |: body |1. end1 :| |2. end2 ||      body end1 body end2

- `|:` opens the repeated section; without it the section starts at the
  beginning of the text (or of the voice), or after the previous repeat.
- Without endings, `:|` closes the section, which is played twice.
- With endings, the body is followed by `|1.`; ending k is closed by
  `:|` and MUST be followed by `|k+1.` (`:|2.` is the same as `:| |2.`);
  the last ending is closed by `||` or by the end of the text. There are
  as many passes as endings, at least two.
- Repeats do not nest. `|:`, `:|`, `|N.` and `||` are bar checks.
- In relative mode every pass starts from the previous note the repeat
  had at its start (so every pass has the same pitches), and every
  ending starts from the note that ends the body; the same holds for the
  passes of a group `N(...)`.

The expansion inserts, at the cursor, zero-length events of kind
`repeat`: `start` before pass 1, `again` (with `value` = pass number)
before each following pass, `ending` (with `value` = its number) before
each ending, `end` after the last pass. A `||` outside a repeat is just a
bar check. A repeat that is open, closed twice, wrongly numbered or with
a single ending is an error.

### 8.8 Text indications

`$"text"` places a **text indication** (rit., dolce, a tempo…) at the
cursor: an event of kind `text` with `name` = the text and duration 0.
It does not change the sound: tempo and dynamics are changed by their
own commands.

### 8.9 Bar anchors

`bar=N` (N an integer from 1 to 99999) moves the cursor to the **start of
bar N** of the song, using the same bar positions as the bar checks
(section 12.3: bar 1 starts at beat 0, or after the pickup bar if the song
has one; each bar lasts `4 × num / den` beats of the meter in force).

- If the cursor is **before** that point, the gap is filled with silence:
  one event of kind `rest` from the cursor to the start of bar N, with
  the velocity in force, and the cursor moves to the anchor. A tie (`~`)
  cannot reach an anchor that needs silence (error).
- If the cursor is **exactly** there, nothing happens.
- If the cursor is **already past** it, the text is still valid and the
  cursor stays where it is (an anchor never goes back); it is reported
  as a warning (section 10.2).

The anchor is meant to say where a part enters (`bar=29`) instead of
counting the rests by hand, and to catch a part that has drifted from the
bars it was planned on. It has no duration of its own: it changes no
state and no grid. Inside a pattern or a repeated group it is evaluated
at every repetition, at the absolute position in the song; in a voice
block each voice reaches the bar from the block's own start.

### 8.10 Chord symbols

`$Am7`, `$G7/B`: a **chord symbol** written above the staff, which does
not sound (a lead sheet's harmony over a melody). It is an event of kind
`harmony` at the cursor, with `symbol` and `bass` and duration 0. The
quality MUST be one of section 9.1. A transposition in force (section
7.8) transposes it like a chord.

### 8.11 Navigation: D.C., D.S., Coda, Fine

The signs of a score that send the player back are written as tokens:

| Token | Sign |
| --- | --- |
| `$segno` | 𝄋 segno |
| `$coda` | 𝄌 coda (where the coda starts) |
| `$tocoda` | "to Coda": on the way back, jump to `$coda` from here |
| `$fine` | Fine: on the way back, stop here |
| `$dc` | D.C. (da capo): go back to the start |
| `$ds` | D.S. (dal segno): go back to `$segno` |

Like repeats, they are expanded before interpretation (after patterns,
groups and repeats are read):

    A $fine B $dc                       A B A
    $segno A $tocoda B $ds $coda C      A B A C

- The text is played up to `$dc` or `$ds`; then from the start (`$dc`)
  or from `$segno` (`$ds`) up to `$fine`, or up to `$tocoda` and then
  from `$coda` to the end, or, with neither, up to the jump again.
- On the way back the repeats are played once, with their last ending
  (section 8.7), as is customary; the passes of groups `N(...)` are
  played as written.
- In relative mode the way back starts from the previous note the text
  had at the point it goes back to, and the coda from the one before the
  jump.
- A text has at most one `$dc` or `$ds`. It is an error to write a `$ds`
  without a `$segno` before it, both `$fine` and `$tocoda`, a `$fine` or
  `$tocoda` that is not between the point it goes back to and the jump, a
  `$tocoda` without a `$coda` after the jump, a `$coda` after the jump
  without a `$tocoda`, and music after the jump outside the coda (only bar
  checks may follow it).
- Without a `$dc` or `$ds` the signs only mark the score.

The expansion inserts zero-length events of kind `navigation` with
`name` = the sign, in the order they are played: `segno`, `coda`,
`tocoda`, `fine` where they are met the first time; the jump as `dc` or
`ds`, followed by `_fine` or `_coda` when the way back ends at `$fine` or
at the coda (`ds_coda`: "D.S. al Coda"); on the way back only the final
`fine`, or the `tocoda` and the `coda` where the coda starts.

### 8.12 Pattern transformations

A reference can be followed by **functions** that transform the pattern
(2.12), written with no spaces after its name: `%Tema.invert`,
`%Motivo.sequence(3,-1)`. Functions work on the events of the expanded
pattern, are applied from left to right, and may be mixed with `+N`
anywhere in the chain: `%Tema.invert(e*5).retro+5` is the inversion, then
the retrograde, then the transposition. `3%Tema.retro` repeats the result
of the whole chain.

```
reference := [count] "%" name step*
step      := ("+" | "-") integer | "." function [ "(" argument ("," argument)* ")" ]
```

Each function has an English name and an Italian alias, compared without
regard to case. An argument may be left out only if the table says so.

| Function | Alias | Arguments | Effect | Duration |
| --- | --- | --- | --- | --- |
| `.octave(n)` | `.ottava(n)` | n: integer | every pitch moves by n octaves, like `+12n` | same |
| `.invert(axis)` | `.inverti(axis)` | axis: a note, optional | chromatic inversion: pitch p becomes 2 × axis − p; without an axis, the first pitch of the pattern (of a block, its lowest note) | same |
| `.step(n)` | `.grado(n)` | n: integer | diatonic transposition: n degrees in the scale of the reference key | same |
| `.augment(k)` | `.aumenta(k)` | k: number > 0 | every duration and position × k | × k |
| `.diminish(k)` | `.diminuisci(k)` | k: number > 0 | every duration and position ÷ k | ÷ k |
| `.retro` | `.retrogrado` | | the events in reverse order | same |
| `.sequence(n,step)` | `.progressione(n,step)` | n: integer ≥ 1, step: integer | the pattern n times, presentation k (from 0) moved by k × step degrees, as with `.step` | × n |
| `.vel(x)` | `.vel(x)` | x: `+N` or `-N` (relative, limited to 1-127), `1`-`127` or a dynamic (absolute) | changes the velocity of sounding events; automations are not touched | same |
| `.canon(delay,int,voices)` | `.canone(delay,int,voices)` | delay: a note value (`'2`, `'4.`, `'8T`); int: semitones, optional, 0; voices: 2 to 4, optional, 2 | voice k (from 0) is the pattern transposed by k × int semitones, after a rest of k × delay | + (voices − 1) × delay |
| `.thirds` | `.terze` | | adds a second voice with the same durations, a diatonic third below each note | same |

A note argument is written as in the notation (`e*5`, `bb*3`); without an
octave it takes the default octave.

**Reference key** (`.step`, `.sequence`, `.thirds`): the `key=` written in the
pattern for each note; otherwise the `key=` in force at the reference;
otherwise the `Tonalita:` in force at the bar of the reference; otherwise
C major, with a warning. A transposition (`+N`, `transpose=`) moves the
reference key with it.

**Notes outside the scale** keep their alteration: a note is its degree
with an offset, the degree moves and the offset stays (`c#` in C major one
degree up is `d#`, and `c` in D major one degree up is `db`; the third
below `c#` in C major is `a#`).

**Chord symbols** with `.step` and `.sequence`: the root moves in the
scale, the bass too. A chord of the scale (triad or seventh) takes the
quality of the new degree (in C major `C` → `Dm`, `Cmaj7` → `Dm7`, `G7` →
`Am7`); any other keeps its quality, with a warning.

**What else moves.** Rests and percussion follow the functions on time
and order and are not changed by those on pitch. `.retro` keeps velocity,
marks and lyrics on their event (with a warning for lyrics), swaps the two
ends of a slur, and keeps a grace note before its note.

**More voices.** `.canon` and `.thirds` give several voices, on the
same track, numbered from the voice of the reference, as a voice block
(section 8.4). Automations, pedal, text and chord names stay in the first
voice of a canon; lyrics stay in the first voice of `.thirds`. The other
functions and `+N` then apply to every voice, and `.invert` without an
axis takes the first pitch of each voice. `.retro` reverses the whole
block: a voice that ends early gets a closing rest first, so it starts
late after the reversal. `.canon` and `.thirds` need a single voice as
input. `.canon` transposes chromatically, as `+N` does, so chord symbols
and blocks are allowed; percussion only with int 0. `.thirds` takes
melodies only.

**State.** As with any reference (section 8.2), nothing a transformed
pattern writes stays in force after it. The bar checks written in the
pattern are not checked.

**Errors.** An unknown function (the error suggests the nearest name), a
missing, extra or wrong argument, a space inside the parentheses, a pitch
outside MIDI 0-127, a duration shorter than `'128`, `.invert` on a chord
symbol or with no pitch and no axis, a tie or slur that enters the
reference, `bar=N` and navigation signs in the pattern, `tempo=` in the
pattern with `.augment`, `.diminish`, `.retro`, `.sequence` or `.canon`,
slides, automations and pedal in the pattern with `.retro`, a delay that is
not a note value, voices outside 2-4, a transposed canon on percussion,
`.thirds` on chords, blocks or percussion, `.canon` or `.thirds` on several
voices. A function outside a pattern reference (`C.retro`) is an error.

### 8.13 Arpeggios

An arpeggio turns a chord into a **broken chord**: its notes in succession
on a grid (2.12). `$arp` (section 6.11) is different: a rolled chord, whose
notes enter one after the other and then sound together.

| Form | Example | Applies to |
| --- | --- | --- |
| on a pattern | `%Giro.arpeggio(alberti,8)` | every chord and block of the pattern |
| on a chord or block | `Cmaj7.arpeggio(up,8)`, `Cmaj7.drop2.arpeggio(up)`, `[c e g].arpeggio(down)` | that chord or block |
| state command | `arp=alberti,8` … `arp=off` | the chords and blocks that follow |

All three take a **type** and a **grid**, the first optional (`up`), the
second optional (the grid unit in force, at the reference for a pattern and
at each chord otherwise). The grid is written as a grid command without the
colon: `8`, `16`, `8T`.

| Type | Alias | Order, from the lowest note |
| --- | --- | --- |
| `up` | `su` | low to high, repeated |
| `down` | `giu` | high to low, repeated |
| `updown` | `sugiu` | up and down, without repeating the ends |
| `alberti` | `alberti` | low, high, middle, high (with two notes: low, high) |

The notes are those the chord would sound, after the voicing for the
track's instrument (section 9.3), the bass of a slash chord being the
lowest; those of a block are its notes. A chord of duration D becomes notes
of the grid's duration that run through the order until they fill D; the
last is shortened if D is not a multiple. A tied chord is arpeggiated as one
chord. The notes have the chord's velocity, swing and shift. The chord's
marks go on the first note, except `$fermata`, which goes on the last; its
lyric goes on the first.

**On a chord or block.** `.arpeggio` comes after the voicing style and
before the marks: `2Cmaj7.drop2.arpeggio(up,8)$fermata`. The name
`arpeggio` is reserved: no voicing style may have it.

**State command.** `arp=type` or `arp=type,grid`; `arp=off` removes it. It
is state like `swing=`: it lasts until `arp=off` or `reset:`, a voice
inherits it, and what a pattern writes ends with it (section 8.2). It
applies only to chords and blocks. On percussion it has no effect, with a
warning. A chord with `$arp` under `arp=` stays rolled.

**Precedence.** What is written on a chord wins over `arp=`:
`.arpeggio(down)` changes it, `.arpeggio(off)` keeps the chord held. `off`
is not allowed on a pattern. On a pattern, chords already arpeggiated
inside it are single notes and stay as they are.

**Errors.** `.arpeggio` on a note, percussion or a block with percussion;
`.arpeggio` with `$arp` on the same chord; an unknown type; an invalid grid;
a space inside the parentheses; on a pattern, several voices, percussion, or
`off`.

---

## 9. Chords and drums

### 9.1 Chord qualities

A chord symbol is a root (A-G with optional accidental) plus a quality.
Intervals are semitones above the root:

| Quality | Intervals | | Quality | Intervals |
| --- | --- | --- | --- | --- |
| (none), `maj` | 0 4 7 | | `m6` | 0 3 7 9 |
| `m`, `min` | 0 3 7 | | `9` | 0 4 7 10 14 |
| `7` | 0 4 7 10 | | `maj9` | 0 4 7 11 14 |
| `maj7` | 0 4 7 11 | | `m9` | 0 3 7 10 14 |
| `m7`, `min7` | 0 3 7 10 | | `mMaj7` | 0 3 7 11 |
| `dim`, `°` | 0 3 6 | | `m7b5` | 0 3 6 10 |
| `dim7`, `°7` | 0 3 6 9 | | `add9` | 0 4 7 14 |
| `aug` | 0 4 8 | | `7sus4` | 0 5 7 10 |
| `sus2` | 0 2 7 | | `7b9`, `7alt` | 0 4 7 10 13 |
| `sus4` | 0 5 7 | | `7#9` | 0 4 7 10 15 |
| `6` | 0 4 7 9 | | `5` | 0 7 |
| `11` | 0 4 7 10 14 17 | | `13` | 0 4 7 10 14 21 |
| `maj13` | 0 4 7 11 14 21 | | `7#5`, `aug7` | 0 4 8 10 |
| `7b5` | 0 4 6 10 | | `m11` | 0 3 7 10 14 17 |
| `m13` | 0 3 7 10 14 21 | | `69` | 0 4 7 9 14 |
| `maj7#11` | 0 4 7 11 18 | | `7#11` | 0 4 7 10 18 |
| `9sus4` | 0 5 7 10 14 | | `7b13` | 0 4 7 10 20 |
| `add11` | 0 4 7 17 | | `madd9` | 0 3 7 14 |
| `7sus2` | 0 2 7 10 | | `sus` | 0 5 7 |
| `13b9` | 0 4 7 10 13 21 | | | |

The six-nine chord is written `69` (`C69`): in `C6/9` the slash would be
the alternate bass.

An unknown quality is an error.

### 9.2 Realization

The **pitch-class content** of a chord is normative: the root plus the
intervals above, and the bass if any. The exact voicing (which octaves,
which notes are doubled or omitted) is **implementation-defined** and
depends on the instrument; the reference algorithm is:

- base = MIDI(root, octave) (section 5, octave from the token or the
  instrument);
- instrument style `monophonic`: the root only; `root_fifth`: root and
  fifth (if the quality has one); otherwise (`spread`) every interval;
- each note is moved by octaves into the instrument's range;
- with a bass `/X`: a note of pitch class X is added below all the
  others.

### 9.3 Voicing styles

`.style` after the chord requests a voicing: general styles `close`,
`open`, `inv1`, `inv2`, `inv3`, `shell`, `noroot`; keyboard styles
`left`, `right`, `spread`; guitar styles `barre`, `Caged`, `cAged`,
`caGed`, `cagEd`, `cageD`, `drop2`, `drop3`, `triad`, `power`,
`openpos`, `hendrix`, `top`, `bottom`. An unknown style is an error.
Styles of another instrument family fall back to the nearest general one
(implementation-defined).

### 9.4 Instruments

A track's instrument gives the default octave, the range and the chord
style, and its General MIDI program. The built-in instruments are:

| Name | GM program | Default octave | Range (MIDI) | Chord style |
| --- | --- | --- | --- | --- |
| Piano | 0 | 4 | 21-108 | spread |
| Guitar | 25 | 3 | 40-88 | spread |
| Bass | 33 | 2 | 28-60 | root_fifth |
| Trumpet | 56 | 4 | 54-82 | monophonic |
| Drums | — (channel 10) | 4 | — | — |

Other names are resolved by an implementation-defined table of aliases
(e.g. `violin`, `electric_bass`, `drum_kit`) and General MIDI names.
Names are compared without case and accents, with every character that
is not a letter or a digit read as `_` (`Flûte à bec` is `flute_a_bec`).
The reference implementation also knows the common Italian, French and
Spanish names (`flauto`, `violoncelle`, `batería`, …); a partial match
with a General MIDI name (`alto` for Alto Sax) needs at least 4
characters. A name that resolves to nothing plays as program 0 (piano),
and readers SHOULD warn about it, at the line of the track header.

An instrument may be **transposing** (section 12.2, `trasposizione=N`):
N is the number of semitones between what it plays and what is written
in its part (a B♭ trumpet is −2). The text is always written at sounding
pitch; the transposition only changes the written part of the score.

### 9.5 Drum names

| Name | GM note | Name | GM note | Name | GM note |
| --- | --- | --- | --- | --- | --- |
| kick | 36 | kick2 | 35 | snare | 38 |
| snare2 | 40 | rimshot | 37 | clap | 39 |
| hihat | 42 | hihat_open | 46 | hihat_pedal | 44 |
| tom1 | 48 | tom2 | 45 | floor | 41 |
| tom_hi | 50 | tom_lowmid | 47 | tom_highfloor | 43 |
| crash | 49 | crash2 | 57 | ride | 51 |
| ride2 | 59 | ride_bell | 53 | china | 52 |
| splash | 55 | tambourine | 54 | cowbell | 56 |
| bongo_hi | 60 | bongo_low | 61 | conga_mute | 62 |
| conga_open | 63 | conga_low | 64 | timbale_hi | 65 |
| timbale_low | 66 | cabasa | 69 | maracas | 70 |
| claves | 75 | woodblock_hi | 76 | woodblock_low | 77 |
| side_stick | 37 | vibraslap | 58 | agogo_hi | 67 |
| agogo_low | 68 | whistle_short | 71 | whistle_long | 72 |
| guiro_short | 73 | guiro_long | 74 | cuica_mute | 78 |
| cuica_open | 79 | triangle_mute | 80 | triangle | 81 |

**Abbreviations** (2.13). Each name above can be written with one of the
abbreviations in the table, anywhere the long name is valid: percussion
tracks, patterns, blocks `[bd hh]`, grace notes. A reader turns them into
the long name when it reads. An abbreviation is never a single letter,
never reads as a note (`ab`, `bb`, `cb`, `db`, `eb`, `fb`, `gb` stay
flats: the cowbell is `cow`) and never equals an existing name. A file
that uses them declares `ST: 2.13`.

| Name | Abbreviations | Name | Abbreviations |
| --- | --- | --- | --- |
| kick | `bd`, `kk` | bongo_hi | `bh` |
| snare | `sn`, `sd` | bongo_low | `bl` |
| hihat | `hh` | conga_mute | `cm` |
| hihat_open | `oh`, `hho` | conga_open | `co` |
| tom1 | `t1` | conga_low | `cl` |
| tom2 | `t2` | timbale_hi | `th` |
| floor | `ft` | timbale_low | `tl` |
| crash | `cr` | cabasa | `cab` |
| ride | `rd` | maracas | `mr` |
| kick2 | `bd2` | claves | `cv` |
| rimshot | `rs` | woodblock_hi | `wbh` |
| clap | `cp` | woodblock_low | `wbl` |
| snare2 | `sn2`, `sd2` | side_stick | `ss` |
| hihat_pedal | `ph`, `hhp` | vibraslap | `vs` |
| tom_lowmid | `mt` | agogo_hi | `ah` |
| tom_hi | `ht` | agogo_low | `al` |
| tom_highfloor | `hf` | whistle_short | `ws` |
| china | `ch` | whistle_long | `wl` |
| ride_bell | `rb` | guiro_short | `gs` |
| tambourine | `tb` | guiro_long | `gl` |
| splash | `sp` | cuica_mute | `qm` |
| cowbell | `cow` | cuica_open | `qo` |
| crash2 | `cr2` | triangle_mute | `tm` |
| ride2 | `rd2` | triangle | `tri` |

---

## 10. Errors and warnings

### 10.1 Errors

A track text with an error is **invalid** and produces no events. A
conforming parser MUST report at least these errors:

- unclosed block, group, voice block or lyric;
- a token matching no rule of section 3 (including `;` outside a voice
  block and `|` inside a block);
- unknown percussion name, chord quality or voicing style;
- velocity outside 1-127; grid with N = 0; note value other than 1, 2,
  4, 8, 16, 32, 64, 128 (or `g`, `G`); a tempo outside 1-999 or with a
  note value that is not one of these;
- a note outside MIDI 0-127;
- `*+` or `*-` outside relative mode; a key that is not valid or has more
  than 7 accidentals;
- a ramp not after a velocity, tempo or control command, or not closed
  as required by sections 7.3 and 7.5;
- an automation value outside its range; a hairpin on a rest or inside
  an open `expr` ramp;
- an unknown mark, or a mark other than `$fermata` on a rest; a repeat
  not written as required by section 8.7;
- a tie or slur not used as required by sections 6.9 and 6.10; a swing
  value outside 50-80; a shift outside −500..500 ms; a bar anchor that is
  not an integer from 1 to 99999, or that needs silence while a tie is
  open; a transposition outside −60..60 (`transpose=` or `%Name+N`) or
  that takes a note out of MIDI 0-127; `reset:` while a velocity or tempo
  ramp is open;
- an undefined pattern, a too-deep or cyclic reference, an unresolvable
  MIDI reference, a MIDI reference without quotes or with an unclosed
  quote;
- an empty block `[]` or an empty voice block;
- a grace note not used as required by section 6.12; a chord symbol with
  an unknown quality; navigation signs not written as required by
  section 8.11.

### 10.2 Warnings

Warnings do not make the text invalid.

**Bar checks.** Bar lines come from the song's meter (section 12.3):
bar 1 starts at beat 0 and each bar lasts `4 × num / den` beats of the
meter in force; with a pickup of P beats, the first bar line is at P and
closes bar 0 (the pickup), and bar 1 starts there. A track that starts later in the song (a box, section
12.4) is checked at its absolute position. The checks are processed in
time order with a running **shift** (initially 0):

1. expected = position − shift; if expected is 0 (the start of the
   song) the check is correct and nothing changes;
2. find the bar line nearest to *expected*, never the one at beat 0; on
   a tie, the earlier one; let it start bar k;
3. delta = expected − that line. If delta ≠ 0, report "bar k−1 has
   |delta| beats too many (delta > 0) / too few (delta < 0)" at the `|`;
4. shift = shift + delta.

So a missing note is reported once, not at every following check. A `|`
repeated by a group or a pattern is reported at most once (at the group
or reference). Each voice of a voice block is checked on its own,
starting from the shift at the block; the shift after the block is the
one before it.

**Bar anchors.** A `bar=N` reached by a cursor that is already past the
start of bar N (section 8.9): reported at the anchor, with the bar number
N, once per token even if repeated.

**Lyrics.** More syllables than pending events (section 8.5): reported
at the lyric token.

---

## 11. The event model

Interpreting a track produces a list of events. Each event has:

| Field | Type | Meaning |
| --- | --- | --- |
| `kind` | string | `note`, `chord`, `percussion`, `rest`, `block`, `slide`, `sustain`, `tempo_marker`, `control`, `repeat`, `text`, `harmony`, `navigation` |
| `start` | number | start, in beats from the beginning of the track |
| `duration` | number | duration in beats (0 for `sustain` and `tempo_marker`, and for `control` without a ramp) |
| `velocity` | 1-127 | current velocity (default 80) |
| `letter`, `octave` | | note pitch (`note`, first tap of `slide`), with the accidental that sounds: the key's one included, none for a natural, the octave resolved |
| `symbol`, `voicing`, `bass`, `octave` | | chord (`chord`); `symbol` and `bass` also for `harmony` |
| `name` | string | drum name (`percussion`); `on`/`off` (`sustain`); automation name (`control`); sign (`navigation`) |
| `items` | list | atoms of a `block`: each with `kind` and its fields |
| `articulation` | string | `staccato`, `mute`, `legato` |
| `slide_points` | list | taps after the first (`slide`), as [letter, octave] |
| `slide_segment_durations` | list | segment durations (`slide`) |
| `bpm` | number | tempo in quarter notes per minute (`tempo_marker`) |
| `beat_unit` | string | the note counted by the tempo, as written (`4.`), when given (`tempo_marker`) |
| `value` | number | automation value (`control`; at the end of a ramp) |
| `start_value` | number | value at the start of a ramp (`control`) |
| `curve` | string | ramp curve: `lin`, `exp`, `log`, `s` (`control` ramps) |
| `slur` | string | `start`, `continue`, `stop` (slurred events, section 6.10) |
| `swing` | list | [pair, ratio] while swing is on (section 7.6) |
| `shift` | integer | milliseconds of micro-timing, when not 0 (section 7.7) |
| `decorations` | list | marks of the event (section 6.11) |
| `voice` | integer | voice number (1 outside voice blocks) |
| `lyric` | string | syllable (sung events) |
| `verses` | object | syllables of verses 2 and up: verse number → syllable |
| `grace` | string | `acciaccatura` or `appoggiatura` (grace notes, section 6.12) |

Events appear in interpretation order (all events of the first voice of
a block, then the second voice, …), which is not necessarily sorted by
`start`. The note letter keeps the accidental as written (`eb` and
`e♭` are both `e` with a flat for pitch purposes).

---

## 12. The song file (`.st`)

A song file is UTF-8 text made of **lines** grouped into **blocks**. A
block starts with a header line and continues with body lines until an
empty line or the next header. Lines are compared after removing leading
and trailing whitespace. Lines outside any block that match no header are
ignored (free text). Readers skip a byte order mark (BOM) at the start of
the file.

### 12.1 Song headers

| Line | Meaning |
| --- | --- |
| `ST: 2.14` | version of the language the file is written in |
| `Tempo: 120 BPM` | tempo (also with decimals: `Tempo: 101.4 BPM`) |
| `Tempo: 1: 120, 5: 140` | tempo per bar (bar: bpm, …; `1: 96.5, 2: 98.25`) |
| `Metrica: 3/4` | meter |
| `Metrica: 1: 4/4, 5: 3/4` | meter per bar |
| `Levare: 1` | pickup bar, in beats (`1`, `1.5`, `1/2`; section 12.3) |
| `Tonalita: Am` | key (A-G, optional accidental, optional `m`) |
| `Tonalita: 1: C, 17: G` | key per bar (bar: key, …) |
| `Titolo: Blue Moon` | title |
| `Autore: R. Rodgers` | composer |
| `Parole: L. Hart` | lyricist |

With a per-bar list, the song tempo/meter/key is the bar-1 value, or the
first value if bar 1 is not listed. A tempo is a number of quarter
notes per minute, whole or with decimals (2.9), as in `tempo=72.5`
(section 7.2); a whole value with a decimal point (`96.0`) is the same
as `96`. Writers SHOULD write decimals only when the tempo is not whole,
so that a file without them can still be read by 2.8 readers, which do
not recognize a `Tempo:` line with decimals at all. `Tempo`, `Metrica`, `Levare`,
`Tonalita`, `Titolo`, `Autore` and `Parole` are case-insensitive; the
other headers are written as shown. The title, composer and lyricist run
to the end of the line; without a title, a score uses the file name.

**Version.** `ST: M.m` is optional and goes before the other blocks. A
reader that meets a version newer than the one it knows SHOULD warn that
parts of the file may not be read; writers SHOULD write it. Readers of
versions before 2.6 ignore it (it is a line outside any block).

**Files before 2.12.** A file that declares a version before 2.12, or
none, was written when the grid unit, velocity, swing and shift of a
pattern stayed in force after the reference. Readers MUST keep its sound:
they read it as if each reference were followed by what the pattern left
in force (the reference implementation rewrites the text this way, and
`st-language upgrade` saves it as a 2.12 file). A file with no patterns
reads the same under both rules.

**Keywords.** The keywords of the file can be written in Italian or in
English: `Metrica`/`Meter`, `Tonalita`/`Key`, `Levare`/`Pickup`,
`Traccia`/`Track`, `Strumento`/`Instrument`, `Conversione`/`Conversion`, `Titolo`/`Title`,
`Autore`/`Composer`, `Parole`/`Lyricist`; in an instrument body
`percussione`/`percussion`, `ottava`/`octave` and
`trasposizione`/`transposition`; yes/no values as
`si`/`yes`/`no`. Writers SHOULD use the Italian forms, which every
version reads.

### 12.2 Blocks

| Header | Body |
| --- | --- |
| `Pattern %Name:` | the pattern's tokens |
| `Traccia Name [Instrument]:` | track text |
| `Piano:`, `Piano 2:` (a known instrument name: default, declared with `Strumento Name:`, General MIDI or alias, written in full; optional index) | text of the track `Piano` / `Piano 2`; a `Name:` line with a body under it whose name is not a known instrument (`Pianoo:`) opens no track and gives a warning |
| `Box Track "Name" \|beat:` | a box of the track `Track` starting at `beat` |
| `Strumento Name:` | instrument definition (`program=40 percussione=no ottava=3 range=36-96 poly=si voicing=spread`, optionally `trasposizione=-2`, section 9.4); a block without `program=` defines nothing |
| `Mixer Track:` | `volume` (0-200), `pan` (-1…1), `mute`, `solo` (`si`/`no`) of a track; readers ignore the keys they do not know |
| `Conversione Track:` | the audio track the note track `Track` was converted from, and the conversion choices (2.10, below) |

Track and box bodies keep their **line breaks** (comments end at line
ends); pattern bodies are tokenized. Instrument, mixer and conversion blocks
are read before the tracks, wherever they are in the file. Track names
SHOULD be different: tracks with the same name are all read and played, with
a warning, but `Box` and `Mixer` blocks find a track by its name. Applications MAY
add other block types (SoundText uses `Effetti`, `Plugin`, `Catena
master`, `Audio`, `Master:` and `Ambiente:`); readers MUST skip blocks
they do not know. A track whose instrument is `Audio` has no notation.

**Conversion.** A note track made by converting an audio track into
notation (melody, drums or chords recognized in the recording) MAY have
one `Conversione Track:` block (`Conversion` in English), so that the
conversion can be redone after the audio changes. Its body is made of
`key=value` pairs and of flags (a key alone); every key has an English
alias:

| Key (alias) | Values | Default | Meaning |
| --- | --- | --- | --- |
| `da` (`from`) | track name in quotes | required | the audio track the note track comes from |
| `modo` (`mode`) | `melodia` `percussioni` `accordi` (`melody` `drums` `chords`) | `melodia` | what is recognized in the audio |
| `griglia` (`grid`) | 4, 8, 16, 32, 64 | 16 | quantization grid (64 = off) |
| `terzine` (`triplets`) | flag | absent | triplet grid (only with 8 and 16) |
| `forza` (`strength`) | 0–100 | 100 | how far each note moves to the grid, in % |
| `finestra` (`window`) | 0–100 | 100 | only notes within this % of half a grid step are moved |
| `swing` | 50–75 | 50 | 50 = straight, 66 = shuffle |
| `nota_minima` (`min_note`) | milliseconds | 0 | shorter notes are dropped |
| `unisci` (`merge`) | milliseconds | 0 | two equal notes closer than this become one |
| `settime` (`sevenths`) | flag | absent | `accordi` only: recognize 7, maj7, m7 |
| `voce` (`voice`) | flag | absent | a sung melody, or beatbox for `percussioni` |

```
Traccia Voce [Audio]:

Traccia Voce (note) [Trumpet]:

Conversione Voce (note):
  da="Voce" griglia=8 forza=80 swing=66
```

The instrument is the note track's own. Readers ignore with a warning,
and still read the song: a block whose header names no track or an
audio track, a second block for the same track, and a block whose `da`
is missing or names a track that does not exist or is not an audio
track. An invalid value (`griglia=12`) gives a warning with the line
number and the default applies; unknown keys are ignored. Writers write
the block only for tracks made by a conversion, after an empty line, with
`da` first and then only the keys that differ from the default; a file
with at least one such block declares `ST: 2.10`. Readers before 2.10
ignore the block (its header is a line outside any block).

**Audio clips (informative).** SoundText writes a clip of an audio track
as `Audio Track "Name" |beat:`, the same form as a box, with
`file="path"` (relative to the song file), optionally `trim=start,end`
(seconds) and `gain=dB`. Since SoundText 1.8 the body may also hold the
keys below, written only when they differ from the default; they are
SoundText's own, and other readers MAY ignore them.

| Key | Example | Meaning | Default |
| --- | --- | --- | --- |
| `fade=` | `fade=0.5,1.2` | fade in and fade out, in seconds of the song | `0,0` |
| `fade_shape=` | `fade_shape=equal` | shape of the fades: `linear` or `equal` (equal power) | `linear` |
| `mute` | `mute` | the clip stays in the song but does not sound | absent |
| `stretch=` | `stretch=1.05` | length in the song / length in the file (time-stretch, pitch unchanged) | `1` |
| `bpm=` | `bpm=96` | the clip follows the song tempo; the tempo it is in time with | absent |
| `take=` | `take=2` | the active take, from 1 (only with `take` lines) | absent |

With several takes, one `take` line per take follows the main line:

```
Audio Voce "Strofa" |0:
  file="Voce ripresa 2.wav" trim=1.02,0 take=2
  take "Ripresa 1" file="Voce ripresa 1.wav" delta=-0.013
  take "Ripresa 2" file="Voce ripresa 2.wav" delta=0
```

`delta` is the time in seconds between the point of that file and the
point of the active file that sound at the same moment. The main line
always names the active file, so a reader that ignores `take` lines
plays the right take.

### 12.3 Bar positions

Bar starts are computed from the meter list: bar 1 starts at beat 0;
the meter in force at bar 1 is the listed bar-1 meter, or 4/4 if the
list does not start at bar 1, or the `Metrica:` value if there is no
list; it changes at each listed bar; each bar lasts `4 × num / den`
beats. Per-bar tempo changes take effect at those positions.

With `Levare: P` (0 < P, less than a whole bar) the song starts with an
incomplete **pickup bar** of P beats, numbered 0: bar 1 is the first full
bar and starts at beat P, and every following bar moves by P. What is
declared for bar 1 (tempo, meter) holds from the start of the song, the
pickup included. A score prints the pickup as an incomplete first measure;
a metronome counts it as the last beats of a bar.

### 12.4 Boxes

When a track has boxes, its text is built from them, in order of start
beat:

- the gap before each box (from the end of the previous box, or 0) is
  filled with a rest: `16: Nr` with N = gap / 0.25 when the gap is a
  whole number of sixteenths; otherwise the exact rest `G: Nr`, where the
  gap is p/q quarter notes in lowest terms, G = 4q and N = p (a gap of
  8/3 after a box that ends on a triplet is `12: 8r`);
- each box contributes `reset: ` followed by its text, so it always starts
  from the initial state (section 7.9); a box whose text contains `//` is
  followed by a line break;
- the parts are joined with spaces. A box starts where the text built so
  far ends (its start beat, unless boxes overlap) and its end is that
  position plus the end of its last event, with its text interpreted at
  that position of the song (so a `bar=N` in it reaches bar N of the
  song). A box whose text is invalid lasts 0: the track is invalid, the
  song can still be read.

The body of a track that has boxes is ignored, so writers leave it empty:
the header alone gives the track's name and instrument.

### 12.5 Solo and mute

The audible tracks are the tracks not in mute; if at least one track is
in solo, only the tracks in solo (and not in mute).

---

## 13. Mapping to MIDI (informative)

The reference exporter writes a Standard MIDI File (format 1, 480 ticks
per beat): a conductor track with tempo and meter, then one track per
audible track:

- channels in order, skipping channel 10, which is reserved for drums;
  every track has its own channel: from the 16th melodic track on, the
  tracks go to the next **port** (a *MIDI port* meta event, FF 21, at the
  start of every track when more than one port is used), 15 melodic
  tracks per port; drum tracks share channel 10 of port 0;
- program change = instrument GM program (drums: bank 120); at the start
  of the track also CC 7 = track volume (at most 127) and CC 10 = pan;
- notes: `note` → its pitch; `chord` → its realization (section 9.2);
  `block` → all atoms; `percussion` → the drum note of section 9.5;
- velocity = event velocity × track volume / 100;
- articulation changes the **sounding** length only: staccato 50 %,
  mute 15 %, legato 115 %;
- `slide` → the first pitch with pitch-bend ramps (bend range set to 24
  semitones via RPN 0);
- `sustain` → CC 64; tempo markers and per-bar changes → set-tempo
  (a MIDI file cannot hold less than about 3.58 beats per minute: a slower
  tempo is written as that);
- meter and meter changes → time signature meta event (FF 58), which only
  has power-of-two denominators: another denominator is written as the
  next power of two up, with the numerator that gives the closest bar
  length (3/3 → 4/4, 6/12 → 8/16, 4/6 → 5/8); a meter with no bar (0/4,
  4/0) is not written;
- marks: `$accent` × 1.25 and `$marcato` × 1.4 on the velocity (at most
  127); `$tr` alternates the note and the next pitch above in the song's
  key (C if none) in 1/8-beat steps, starting and ending on the note;
  `$mordent` plays note, next pitch below, note and `$turn` above, note,
  below, note, each ornament note 1/8 beat long except the last;
  `$fermata` halves the tempo of the whole song during the event;
  `$sfz` × 1.5 and `$fp` × 1.25 on the velocity; `$staccatissimo`
  sounds 25 % of the length; `$trem` repeats the note in 1/8-beat
  strokes; `$arp` delays each note of a chord or block by 1/16 beat
  from the lowest; `$harmonic` sounds as written;
- grace notes: the grace notes before a note sound one after the other
  from the note's start, each 1/8 beat long (at most an equal share of
  the note), and the note starts after them, shortened by as much;
- `harmony` and `navigation` events do not sound;
- repeats are played as expanded; the score export prints a repeat (and
  its endings) instead of the written-out music when it starts and ends
  on bar lines, no note crosses its boundaries and every pass is the same
  as the first in every track; `text` events are printed as words above
  the staff;
- note times with swing → the sounding times of section 7.6; with a
  shift, moved by its milliseconds at the tempo in force (section 7.7);
- slurred events (except the last) with no articulation → legato;
- `control` → control change: `vol` CC 7 (× track volume / 100), `expr`
  CC 11, `pan` CC 10 (`round(64 + 63 × value)`), `mod` CC 1, `rev` CC 91,
  `cho` CC 93, `ccN` CC N; `bend` → pitch bend `8192 + round(value / 24
  × 8192)` (the 24-semitone range is set on the channel, as for slides,
  which use the same pitch bend); `tune` → RPN 1 (channel fine tuning):
  CC 101 = 0, CC 100 = 1, CC 6 and CC 38 with the 14-bit value `8192 +
  round(value / 100 × 8192)` (at most 16383), then CC 101 = CC 100 = 127;
  a ramp is written as a series of values along its curve
  (at most 128 points, at least 10 ticks apart, equal consecutive values
  omitted). The score export draws ramps of `vol` and `expr` (hairpins
  included) as crescendo/diminuendo wedges;
- lyrics → *lyrics* meta events (syllables continuing a word without a
  trailing space, word ends with one; `_` not written); only verse 1.

The score export (informative) writes the song's title, composer and
lyricist, a key change where the per-bar key list changes it, the written
part of a transposing instrument (transposed and with the MusicXML
`transpose` element), chord symbols, grace notes, the new marks, the
navigation signs over the written-out music, and one lyric line per verse.

**MTXT.** The reference implementation also writes the same MIDI as
[MTXT 1.0](https://github.com/Daninet/mtxt) text (one event per line,
times in beats): each track is an MTXT channel numbered port × 16 +
channel, with `meta name`, `voice` (MTXT and General MIDI names) and
drum aliases named after section 9.5; `bend` and `tune` together become
`cc pitch` in semitones. It also reads MTXT back into MIDI.

---

## 14. Conformance suite

[`conformance/cases.json`](conformance/cases.json) contains test cases
(see [`conformance/README.md`](conformance/README.md)): for each input,
either `"error": true` or the expected events (section 11 fields,
numbers rounded to 9 decimals, `voice` omitted when 1, block atoms
without their multiplier) and the expected warnings (character range of
the token and bar number; 0 for lyrics and for the pickup bar; a case
may give the pickup in beats as `pickup`). In the `verses` field the
verse numbers are JSON object keys, so strings. A parser conforms to this
version if it gives the same result for every case.

---

## Appendix A: changes

**2.14.2** — library only, the language is
unchanged: public names for the functions that SoundText uses (the old ones
still work), and `musicxml.set_swing_changes`; importing a score can add a
track that plays its chord symbols (`import --chords`, `chord_track=True`).

**2.14.1** — library only, the language is unchanged: with 2.14.0 the
versions of SoundText that replace an internal function of the library could
not open songs from before 2.12 that use patterns.

**2.14** — corrections and import, the language is unchanged (no file needs
to declare `ST: 2.14`):

- MusicXML (`.musicxml`, `.xml`, `.mxl`) and ABC scores can be imported:
  `st-language import`, `from_musicxml`, `from_abc`, `musicxml_to_text`,
  `abc_to_text`. Repeats, endings and jumps become the signs of the
  language, or the music is written out in full when the signs cannot say
  the same; whatever cannot be written gives a warning;
- ABC export: a section played more than twice says how many times
  (`|:: ... ::|`), it no longer becomes a plain repeat;
- tracks with the same name are all exported (before, the last one took
  the place of the others), with a warning;
- a drum name on a track that is not a drum track no longer stops the
  MusicXML export or disappears from the score: it is written as the note
  it plays;
- tempos below 3.58 no longer stop the MIDI and MTXT export;
- `upgrade` and `accidentals` never overwrite an existing `.bak`: the
  original goes to `.bak2`, `.bak3`...;
- after a block, `rel:` with `transpose=` starts from the block's first
  note as written, as it does after a note;
- a byte order mark no longer hides the first line of the file;
- a wrong `Levare:`, a pattern that cannot be read or a `nan` in `Mixer`
  no longer stop the file from opening; commands print a message instead
  of a traceback for an output that cannot be written and for wrong values
  in an MTXT file;
- a tempo list that does not start at bar 1 also writes the song tempo at
  the start of the MIDI, MTXT and MusicXML files;
- MusicXML: bars with incomplete tuplets always have their full length;
- `check` also warns about notes outside any track (usually after an empty
  line), `Mixer` and `Box` blocks of a missing track and errors in
  patterns no track uses; `--time` and `--tempo` refuse values that are
  not a meter or a tempo;
- the reference implementation refuses a text that groups, patterns and
  functions expand to more than 250,000 items, instead of exhausting the
  memory;
- `relative_text` no longer changes notes when `rel:`, `abs:` or `key=` is
  inside a repeated group, or `key=` comes before `.step` and the like;
- long scores are written much faster.

**2.13** — abbreviations of the drum names (`bd`, `hh`, `sn`, section 9.5)
and the sharp symbol `♯`, accepted wherever `#` is (section 5). The
library gains `PERCUSSION_ALIASES`, `normalize_accidentals`, an
`accidentals=` option on the functions that write text (`"symbols"` or
`"ascii"`), `language_version` and the command `st-language accidentals`.
Files that use `♯` or an abbreviation declare `ST: 2.13`; every other file
is unchanged.

**2.12.2** — the short track header also takes General MIDI names and
aliases written in full (`Flute:`, `Violin:`, `Flauto:`), like the form
`Traccia Name [Instrument]:`; before, the track was lost without a
warning. A `Name:` line that opens a block and does not name a known
instrument gives a warning (section 12.2).

**2.12.1** — library only, the language is unchanged: `expand_to_text` and
`events_to_text` (references and events written as text),
`find_references`, more details in `list_transforms`, and the state at a
point also carries swing, shift and `arp=`.

**2.12** — what a pattern writes (grid unit, velocity, swing, shift) ends
with it, at each repetition (section 8.2). This is a change to the
meaning of valid text, the first one made on purpose; files that declare
an older version, or none, keep their sound (section 12.1), and
`st-language upgrade` converts them. Pattern transformations: `.octave`,
`.invert`, `.step`, `.augment`, `.diminish`, `.retro`, `.sequence` and
`.vel`, with `.canon` and `.thirds` for several voices (section 8.12).
Arpeggios: `.arpeggio` on patterns, chords and blocks, and the state command
`arp=` (section 8.13). A file that uses patterns declares `ST: 2.12`.

**2.11.1** — library only, the language is unchanged: more instrument
names in Italian, French and Spanish (section 9.4), such as
`clavicembalo` and `clavecin` (harpsichord), `corno_inglese`, `cornamusa`,
`flauto_di_pan`, `sax_soprano`, `pianoforte_elettrico`. Only names that
were unknown in 2.11 change.

**2.11** — instrument names (section 9.4): the reference implementation
knows the Italian, French and Spanish names and compares names without
accents; an unknown name gives a warning instead of becoming a piano
silently; a partial match with a General MIDI name needs at least 4
characters (`pan`, `tom` and other short names are now unknown) and comes
after the exact names; General MIDI names written in full with their
parentheses (`Acoustic Guitar (nylon)`) are now recognized. Song files
are unchanged, but a track whose instrument was not recognized before
(`[Flauto]`, `[Basso]`, which became a bassoon) now gets its instrument,
and with it the instrument's default octave, range and chord style: notes
written without an octave can sound in a different octave.

**2.10.2** — library only, the language is unchanged; fixes:
- a `{ ; }` voice block three or more bars long no longer gives a false
  incomplete-bar warning; lyric and `bar=N` anchor warnings inside a voice
  are reported on the block;
- a box with a line holding only `rel:`, `abs:` or `reset:` no longer
  loses the rest when the file is opened again;
- MIDI: a legato note (`c_ c`, slurs) no longer cuts off the same note
  that follows it; two voices in unison sound one note, the longer one;
  a meter whose denominator is not a power of two is written with the
  closest bar length (3/3 → 4/4, before 3/2);
- transposed text keeps the octave of chords whose root crosses C
  (`B*3` +1 → `C*4`) and also transposes `$C7` chord symbols; transposed
  `Cb` and `B#` no longer jump an octave;
- a non-numeric value in `Strumento` or `Mixer` uses the default instead
  of stopping the file from opening; a meter with a zero (4/0) counts
  bars in 4/4 instead of stopping the exports;
- every track gets its own copy of a default instrument: changing it in
  one song no longer changes it in the others;
- commands: `events` with a syntax error prints the message instead of a
  traceback, `--tempo` accepts decimals, a file that is not UTF-8 is a
  read error.

**2.10.1** — library only, the language is unchanged: the `spread`
voicing keeps the fifth on triads (`C` gives C3, C4, E5, G5 instead of
C3, C4, E5) and drops it only from chords of four or more notes, which
are unchanged.

**2.10** — the `Conversione Track:` block records the audio track a note
track was converted from and the conversion choices (section 12.2).
Files without it are unchanged.

**2.9** — the `Tempo:` header accepts tempos with decimals, also in the
per-bar list (`Tempo: 101.4 BPM`, `Tempo: 1: 96.5, 3: 98`), as the
`tempo=72.5` command already did (section 12.1): the tempo measured from
a recording no longer has to be rounded bar by bar. Files without
decimals in `Tempo:` are unchanged.

**2.8** — the gap before a box that is not a whole number of sixteenths
is filled with an exact rest instead of being rounded to sixteenths
(section 12.4): a box after one that ends on a triplet or a quintuplet
no longer shifts by 1/12 or 1/10 of a quarter note. Track texts are
unchanged; a song file gives the same text, and so the same events,
whenever every gap is a whole number of sixteenths.

**2.7** — completions: chord qualities `7#5` (`aug7`), `7b5`, `m11`, `m13`,
`69`, `maj7#11`, `7#11`, `9sus4`, `7b13`, `add11`, `madd9`, `7sus2`,
`sus`, `13b9` (section 9.1); the rest of the General MIDI drum set
(section 9.5); the note value `'128` and the duplet letter `D` (sections
4, 6.6); tempo with decimals and with the counted note `tempo=60'4.`
(section 7.2); grace notes `'g` and `'G` (section 6.12); the marks
`$arp`, `$staccatissimo`, `$sfz`, `$fp`, `$trem`, `$harmonic` (section
6.11); chord symbols `$Am7` (section 8.10); D.C., D.S., Coda and Fine
(section 8.11); lyric verses `"2: ..."` (section 8.5); in the song file
the title, composer and lyricist, the key per bar and transposing
instruments (sections 9.4, 12.1, 12.2). Every valid 2.6 text is valid
2.7 text with the same events, except a lyric that starts with a digit
1-9, a colon and a space, which is now a verse number (section 8.5).

**2.6** — consolidation: `reset:` (section 7.9), used as the box prefix
(section 12.4); the table of state inheritance (section 4); MIDI file
names in quotes, `&"Name"+N` / `&"Name"-N` (sections 2.2, 3, 8.3), with
the conversion of the old form when reading files; the `ST:` version
header, the pickup bar `Levare:` (sections 12.1, 12.3) and English
keywords in the song file; an instrument block needs `program=`. Every
valid 2.5 track text without MIDI references is valid 2.6 text with the
same events; one with MIDI references is, after the conversion of
section 8.3.

**2.5** — bar anchors `bar=N` (section 8.9) and the warning for a track
that is past the bar; transposition `transpose=N` and `%Name+N`
(section 7.8). Every valid 2.4 text is valid 2.5 text with the same
events.

**2.4** — micro-timing `shift=N` in milliseconds (section 7.7) with the
event field `shift`; the automation `tune=` in cents (section 7.5); in
MIDI, more than 15 melodic tracks use more ports instead of sharing
channels (section 13). Every valid 2.3 text is valid 2.4 text with the
same events.

**2.3** — relative octaves `rel:` / `abs:` with `*+` and `*-`, the key
`key=K` with the natural `n` / `♮` (section 5); patterns read in the
initial pitch state. Every valid 2.2 text is valid 2.3 text with the
same events.

**2.2** — repeats `|: :|` with endings `|1.` `|2.` and `||` (section
8.7), marks `$accent`, `$marcato`, `$tenuto`, `$fermata`, `$tr`,
`$mordent`, `$turn` (section 6.11), text indications `$"…"` (section
8.8); `repeat` events also for groups `N(…)` with N ≥ 2; a bar check at
the very start of the song is always correct. The events of a 2.1 text
are the same, plus the `repeat` events of its groups.

**2.1** — ties `~` (section 6.9), slurs `( )` (section 6.10), swing
`swing=N` / `swing16=N` (section 7.6), the automations `ccN=` and `bend=`
(section 7.5); the event fields `slur` and `swing`. Every valid 2.0 text
is valid 2.1 text with the same events.

**2.0** — removed the duplicate forms, so that each thing has one
spelling: the octave is only `*n` (`c/4` and the chord octave `C7/3`
are no longer valid; `/` is only the alternate bass), the tempo command
is `tempo=N` instead of `N§`. In the song file a short track header needs
a space before the index (`Guitar 2:`; `Guitar2:` is the instrument
`Guitar2`). Texts using the removed forms are invalid.
Slides have a single rule (section 6.8): the old "legacy" form, where a
chain without multipliers after the first tap divided one unit among its
glides, is gone. The song file no longer accepts the alternative
`Instrument Name:` blocks (with `type:`, `volume`, `pan`) and the
`Name — Instrument:` track headers.

**1.1** — automations (`vol=`, `expr=`, `pan=`, `mod=`, `rev=`,
`cho=`, section 7.5) with their ramps, ramp curves (`>>exp`, `>>log`,
`>>s`, section 7.3), hairpins on sounding tokens (`c<`, `c>`), the
`control` event. Every valid 1.0 text is valid 1.1 text with the same
events.

**1.0** — first published version: notation, voices, note values,
lyrics, bar checks, comments, song file format, conformance suite.
