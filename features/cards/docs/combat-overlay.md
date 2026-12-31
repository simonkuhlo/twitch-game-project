# Combat overlay

`cards.combat` is an [overlay of its own](../../../docs/guide/overlay.md#feature-overlays) for fights: a page that you add to OBS as a Browser Source, `http://127.0.0.1:8090/o/cards/combat`. It shows [duels](duels-and-boss-fights.md#duels) and [boss fights](duels-and-boss-fights.md#boss-fights), one after another: they take turns on its stage. The general overlay shows neither.

| Config (`[overlays.combat]`) | Default |
|------------------------------|---------|
| `script` | `"overlays/combat.js"` |
| `title` | `"Combat"` |
| `stage` | `"main"`, see [Stages](../../../docs/guide/overlay.md#stages) |
| `buffer_ms` | `500`; keep it above `step_ms` of `[settings.boss_fight]` and `[settings.duels.replay]`, or what happens arrives too late to be shown at the right moment |

## Views

What a fight looks like is up to a **view**, a script in `overlays/views/`. Each kind of fight has a setting that chooses one:

| Fight | Setting | Views that ship |
|-------|---------|-----------------|
| Duel | [`view` in `[settings.duels.replay]`](settings.md) | `duel` |
| Boss fight | [`view` in `[settings.boss_fight.overlay]`](settings.md) | `boss_fight` |

Every view gets the same kind of data, so any of them can be chosen for any fight. `sprites` suits both. The other two are made for their own kind: `duel` grows out of the screen with many fighters, and `boss_fight` is cramped without a boss. The [combat lab](combat-lab.md) shows every view with sample fights and saves your choice.

### `duel`

The two sides face each other. Every fighter has a name, picture, health bar, the time until the next action, action cards and passives. In the standard look, a shot is a short bright streak to the target and a melee attack a slash on it; a miss is grey and goes past. Hits are greyish yellow, critical hits bigger and red, and damage numbers are the only text over a fighter. A blocked hit shows a shield, a fighter saved by a card lights up green, a dead one turns grey. At the start the box unfolds, the fighters step in and their health fills up. At the end the winner grows and glows, everyone else fades, and the result ("Bob wins!") appears.

The look is made of choices, set in [`[settings.duels.replay.look]`](settings.md) or with the [combat lab](combat-lab.md): three layouts, and three ways each to show used cards, the action rate, reloading, shots, melee attacks, the start and the end. Every choice is a style file, [`overlays/views/duel/<option>-<choice>.css`](../src/tg_feature_cards/assets/overlays/views/duel/); `base.css` is for all of them. To change one, put your version at the same place below `assets/cards/`. For a new choice, add its file and the value in [`look.py`](../src/tg_feature_cards/combat_overlay/look.py).

### `boss_fight`

The boss is on the left. Next to it are the first `detailed_fighters` who joined, with picture and health; everybody else is below them with name and health bar. Allies are above the viewers, always with picture, an outline and their label. If a detailed fighter dies, a living one gets the place after a moment. A shot flies from the attacker to the target (grey if it misses or is blocked, red if critical), and damage and healing appear as numbers over the boss and the detailed fighters. Damage within a short time is added up to one number. The name of an action card that is no weapon appears for a moment at the fighter who uses it: above the boss, below the others. Who is dead turns grey. In the corner, the time left: until the fight starts, then until the time limit.

It is at the bottom of a 1920 × 1080 screen that is scaled to the size of the source. It stays readable with 100 fighters, but takes up more of the screen the more there are.

### `sprites`

Everybody is a figure on the ground at the bottom of the screen, seen from the side: viewers and allies on the left, the boss big on the right; in a duel, one side on each half. They stroll around their place. Who shoots takes aim first; who has a melee weapon (type `melee`) runs to the target, strikes and runs back; every other action card is held up, with its name above. Who is hit flinches, who dies falls over, and the winners cheer. Late joiners walk in. Name and health are below everyone, and the texts and the time are in a box above the ground.

Choose it with `view = "sprites"` in `[settings.boss_fight.overlay]`, `[settings.duels.replay]` or both, or with the [combat lab](combat-lab.md). Sizes and how far they stroll are in [`[settings.sprites.look]`](settings.md).

Characters and cards can have [pictures of their own](collections.md#sprites). Without, a character is its card image in a circle, with standard hands and weapons. There is one animation each for shooting, striking and using a card: `ANIMATIONS` in [`sprites.js`](../src/tg_feature_cards/assets/overlays/views/sprites.js).

### Your own view

1. Put a script into `assets/cards/overlays/views/` in the project folder, e.g. `mine.js`. A copy of [`boss_fight.js`](../src/tg_feature_cards/assets/overlays/views/boss_fight.js) is a good start.
2. Set `view = "mine"` in `[settings.boss_fight.overlay]` or `[settings.duels.replay]`, and restart the system. (A file called `boss_fight.js` replaces the one that ships, without a setting.)
3. After changing the script, reload the page. The [combat lab](combat-lab.md) shows it with sample fights, also in slow motion.

```js
export function start({ element, fight, assets, clock }) {
  const draw = (fight) => { element.textContent = `${fight.headline} ${fight.count}`; };
  draw(fight);
  return {
    show: draw,
    happen(event, fight) { draw(fight); },
    async leave() {},
  };
}
```

| Name | What |
|------|------|
| `element` | An empty element as big as the page, for this fight alone. It is removed when the fight has left |
| `fight` | The [state](#the-state) |
| `assets` | URL of the feature's asset folder: `${assets}/${fighter.image}` |
| `clock` | The [clock](../../../docs/guide/overlay.md#the-clock): `clock.time` is on the same clock as all times below |
| `show(fight)` | The fight has changed. Called when the page's clock gets to the state's `time` |
| `expect(event, fight)` | The event is known, but not due before `event.t`: up to `buffer_ms` ahead. For what has to begin earlier, like a shot that is to arrive in time. After a reload, `event.t` can also be a moment ago |
| `happen(event, fight)` | One of the [events](#the-events) happened just now. `fight` is how it left the fighters: their health, and whether they are alive |
| `leave()` | The fight is over: disappear within `fight.fade_ms`. `element` is removed when the promise it returns is done |

`expect`, `show`, `happen` and `leave` are optional, and `start` may be `async`. The rest is the same for every view and done by `combat.js`: loading the view, doing everything at the right time, and beginning a new view for every fight. The kit's [building blocks](../../../docs/guide/overlay.md#building-blocks-for-scripts) scale, fade and draw effects.

## The data

Every kind of fight is described in the same way ([`combat_overlay/description.py`](../src/tg_feature_cards/combat_overlay/description.py)). A duel is over before it is shown: its replay goes through the finished fight and sends the same as a fight that is just happening. The state is sent after every step, and is enough to draw the fight from there; the events say what led to it. All times are seconds on the overlay's clock, which stands still while the fight is paused. It starts with the sign-up of a boss fight or the replay of a duel. What doesn't apply is missing.

### The state

| Key | Value |
|-----|-------|
| `fight` | Another one for every fight |
| `view` | The view that draws it |
| `phase` | `sign_up` (boss fight), `start` (duel: everybody is there, `intro_ms`), `fight` or `over` |
| `outcome` | Only when `over`. Boss fight: `won`, `lost`, `time_up`, `draw`, `nobody` or `cancelled`. Duel: `won` or `draw` |
| `winner` | Duel, only when `over`: the `side` that has won |
| `headline`, `count` | Texts, filled in. Boss fight: from `[settings.boss_fight.overlay.texts]`. Duel: only the `headline`, with the result |
| `time` | When the state was like this |
| `since` | Duel: when the phase began |
| `until` | When the phase ends, if that is known |
| `paused` | Whether the time stands still |
| `fighters` | Key → fighter. Those with the same role are in the order they joined. A key stays the same during the fight; it is no name to show |
| `detailed_fighters` | Boss fight: how many to show in detail. Missing: all of them |
| `fade_ms` | How long the view may take to disappear |
| `look` | Settings of the view: `[settings.sprites.look]` for `sprites`, else `[settings.duels.replay.look]` in a duel |

A fighter:

| Key | Value |
|-----|-------|
| `name`, `image` | `image` is the character's, below `assets` |
| `sprite` | Pictures for views that move the fighters, below `assets`: `head` (missing: use `image`), `hand`, `hat`, and `held`, what is in the hands at first |
| `side` | Who has the same number fights together. Boss fight: `0` are the viewers and allies, `1` is the boss. Duel: `0` is the challenger |
| `role` | `fighter`, `ally` or `boss` |
| `label` | Shown before the name, e.g. of allies |
| `health`, `max_health`, `alive` | Once the fight has started |
| `acts` | *Progress* towards the next action. Only in duels |
| `cards` | Key → card. Only in duels |

A card:

| Key | Value |
|-----|-------|
| `name`, `kind`, `image` | `image` is below `assets` |
| `color` | Of its rarity |
| `place` | `character`, `action` or `passive`: who they are, a card they act with, or one that works by itself |
| `weapon_type` | Of a weapon |
| `cycling`, `reloading` | *Progress*, while it does |
| `used_up` | It has no uses left in this fight |
| `burned` | It is a consumable that is gone for good |

A *progress* goes from `since` to `until`. `pace` is `usual`, `faster` or `slower` (see `usual_rate` in the [settings](settings.md)). With `busy`, it starts over again and again, too fast to follow (`busy_below_ms`).

### The events

Each has `t` (when), `type`, and `fighter`: the key of who it happened to.

| `type` | Also has |
|--------|----------|
| `attack` | `by` (the attacker's key), `outcome` (`miss`, `blocked`, `hit` or `crit`), `amount` of damage, `health` after it, `weapon_type`, `held` (picture of the weapon in somebody's hands). Duels: `card` (the key of the weapon) and `text`, the number to show |
| `damage` | `amount`, `health`, in duels `text`: damage by a card's effect |
| `heal` | `amount`, `health`, in duels `text` |
| `action` | `name`: the fighter used this action card, which is no weapon. `held`: its picture in somebody's hands. Duels: also `card`. What it does follows as events of its own |
| `rule` | `name`, `card`: a card of theirs worked by itself. `name` can also be that of a weapon's passive. Only in duels |
| `idle` | It was their turn, but no card was ready. Only in duels |
| `saved` | `health`: a card set it |
| `capped` | `health`: their max health dropped below what they had |
| `joined` | Somebody joined late. The state that follows has them |
| `died` | |
