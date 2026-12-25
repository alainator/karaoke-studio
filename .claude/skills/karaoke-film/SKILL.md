---
name: karaoke-film
description: Make a comic music video of its own for a karaoke song that has none in KaraPOW! Studio, with ks film - write the story as shots, draw and check every picture and take, cut the film, have it checked, and ask the person. Use when a song has no (good) music video and the person asked for one, when `ks film next` names a film, or to repair one that was turned down.
---

# A film for a song without one

You think and look; the Studio draws, remembers and refuses what the rules forbid; the person says yes to the story and
to the film. Your key needs the scope "film". `ks film help` lists the commands.

**First read `ks film rules`, all of it.** At its end stand the things the person turned down in earlier films.

`ks film show SONG` always ends with the next steps. Do them in that order.

## 1. The story

Read the song first (`ks show SONG`: what is sung when). The film tells a story of its own that fits it. Don't quote
lyrics in the story, never draw the real singer or another real person, name no artist, comic or film whose style is
to be copied. Shots change on a line or a beat; most last 4 to 6.5 s (a take has 6.75 s, 10 s at the slowest).

Write a JSON file, then `ks film story SONG story.json`:

```json
{"told": "The whole story in a few sentences.",
 "look": "optional; without it the look of the singer's country. Colors, light, era and place belong here",
 "people": [{"id": "mae", "name": "Mae", "looks": "woman of thirty, short dark wavy hair, mustard cardigan, ring on the left ring finger"}],
 "props":  [{"id": "box", "name": "the dress box", "looks": "flat white cardboard box, no string", "size": [1.9, 0.7]}],
 "places": [{"id": "shop", "name": "the shop", "looks": "one window on the left wall, lamp on the table, wooden floor"}],
 "shots": [{"id": 1, "at": 0, "line": "what happens, one sentence", "feel": "what the viewer should feel",
            "seen": "from behind | wide | faces only | through a window ...", "time": "night",
            "who": ["mae"], "props": ["box"], "place": "shop"}]}
```

- `size` is width and height counted in heads. `at` is a second of the song; the first shot begins at 0.
- Two or three neighbours with the same `page` are one comic page; each panel starts moving at its own `at`. `layout` on
  its first shot: two over one, one over two, three columns, two columns. `"again": 7` shows shot 7's take once more.
- Hands at work, mirrors, smoke, tears, thread and writing come out badly: the Studio refuses such a shot unless it's the
  film's one `"risky": true` with a `why`. Choose the easier picture.

Then stop: the person reads it. A no comes back with notes (`ks film show`); write it again.

## 2. The reference sheet

`ks film draw SONG person:mae "..." --n 4` for every person, prop and place the next steps name: seen from the front,
plain light background, nothing else in it. Look, check, and keep the best: every shot is drawn from these.

## 3. A picture for every shot

`ks film draw SONG 4 "..." --n 4`: describe the scene plainly (who stands where, what the arms do, light, what is
behind). The look and "no text" are added by themselves. Queue several shots, then `ks film wait SONG`.

For each picture: `ks film look SONG p12`, open the PNG, and answer to yourself what is happening before you read the
line again. Then enlarge **every** hand on its own: `--zoom X,Y,W,H` (in 1280x720). Turn the bad ones down at once
(`ks film bad SONG p12 "six fingers on the left hand"`). For the one you want, write the check:

```json
{"what": "what you see happening, in your own words",
 "arms": [{"whose": "Mae's left", "fingers": "four and the thumb round the cup's handle", "zoom": [500,300,120,120], "ok": true}],
 "sizes": {"box": [1.8, 0.7]},
 "story": true, "real": true, "through": true, "joins": true, "same": true, "background": true}
```

`true` means it's fine; `no_hands: true` instead of `arms` when none is seen; a false one needs `wrong`. Be honest: a
picture you wave through is turned down by the person, hours later. Almost right? `--base p12 "change only ..."` and
then `ks film fix SONG p12 --from p15 --box X,Y,W,H`, so that only that spot is new.

Two failed rounds: the Studio wants another shot (`ks film shot SONG 4 --seen "from behind, no hands"`).

## 4. Takes

`ks film move SONG 4 "She breathes and blinks slowly. Both hands stay on the table. The camera is locked."` Little
movement, and what must not move. Look at each: the whole (`ks film look SONG t9`), its last second (`--end`), every hand
and face (`--zoom`). Check it: `what`, `arms` or `no_hands`, `story`, `faces`, `props`, `background`, `end`.

Repairs (`ks film fix SONG t9 --ops '{...}'`) make a new take that is checked again:
`{"play": [[0, 60]]}` only these drawings (`[[0,60],[59,20]]` and then back); `{"hold": {"33": 31}}` one bad drawing;
`{"patches": [{"boxes": [[700,240,60,110]], "from": 2, "drawings": [30, 80]}]}` a spot that stands still, from a good
drawing (`"from": "picture:p12"` from a picture); `{"crop": [x, y, width]}`; `{"mirror": true}`.

## 5. The cut

`ks film cut SONG`, `ks film wait SONG`. The Studio says which shot stands still too long: `ks film shot SONG 4 --cut
'{"slow": 1.3, "from": 0.5}'` (panels: also `x`, `y` from 0 to 1 and `zoom`). Then look yourself: `ks film watch SONG 0:02
0:07 ...` shows moments with the words over them: is a head or hand cut off, do the words stay readable?

## 6. The final check: not by you

Somebody who made nothing of the film does it, best as two agents of their own that get only this:

> `ks film audit SONG watch --as "eyes"` prints times and a question. Look at every shot with `ks film watch SONG T T T T` (four
> moments at least, and single moments enlarge). Say per shot what is happening and anything odd: hands, things that
> change, things that make no sense. Send `{"1": {"what": "...", "odd": "", "small": ""}, ...}` with `ks film audit SONG watch FILE --as "eyes"`.

and the same with `compare --as "twins"`: is it the same person, thing, place each time? Don't tell them the prompts, the
story or what was hard. What they find odd becomes a note: put it right, or answer why it stays (`ks film done`). Small remarks don't hold the
film up; fix them when it's easy. After three rounds of the final check, answer what is left honestly instead of starting again: the person decides.

## 7. The person

`ks film submit SONG --unchecked "..."`: say plainly what nobody checked (you see single moments, you never heard it with the
sound). Then stop. A no comes back as notes, and each is a rule from now on. A yes makes the film a version of the
song; publishing it is the person's button.
