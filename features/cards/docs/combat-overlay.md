# Combat overlay

`cards.combat` is an [overlay of its own](../../../docs/guide/overlay.md#feature-overlays) for fights: a page that you add to OBS as a Browser Source, `http://127.0.0.1:8090/o/cards/combat`. It shows [boss fights](duels-and-boss-fights.md#boss-fights). Duels are still a [cue](cues.md#cardsduel) on the general overlay, but take turns with everything on the combat overlay's stage.

| Config (`[overlays.combat]`) | Default |
|------------------------------|---------|
| `script` | `"overlays/combat.js"` |
| `title` | `"Combat"` |
| `stage` | `"main"`, see [Stages](../../../docs/guide/overlay.md#stages) |
| `buffer_ms` | `500`; keep it above `step_ms` of `[settings.boss_fight]`, or what happens arrives too late to be shown at the right moment |

## Views

What a fight looks like is up to a **view**, a script in `overlays/views/`. Each kind of fight has a setting that chooses one:

| Fight | Setting | Views that ship |
|-------|---------|-----------------|
| Boss fight | [`view` in `[settings.boss_fight.overlay]`](settings.md) | `boss_fight` |

**`boss_fight`**: the boss is on the left. Next to it are the first `detailed_fighters` who joined, with picture and health; everybody else is below them with name and health bar. Allies are above the viewers, always with picture, an outline and their label. If a detailed fighter dies, a living one gets the place after a moment. A shot flies from the attacker to the target (grey if it misses or is blocked, red if critical), and damage and healing appear as numbers over the boss and the detailed fighters. Damage within a short time is added up to one number. The name of an action card that is no weapon appears for a moment at the fighter who uses it: above the boss, below the others. Who is dead turns grey. In the corner, the time left: until the fight starts, then until the time limit.

It is at the bottom of a 1920 × 1080 screen that is scaled to the size of the source. It stays readable with 100 fighters, but takes up more of the screen the more there are.

### Your own view

1. Put a script into `assets/cards/overlays/views/` in the project folder, e.g. `mine.js`. A copy of [`boss_fight.js`](../src/tg_feature_cards/assets/overlays/views/boss_fight.js) is a good start.
2. Set `view = "mine"` in `[settings.boss_fight.overlay]`, and restart the system. (A file called `boss_fight.js` replaces the one that ships, without a setting.)
3. After changing the script, reload the page.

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
| `happen(event, fight)` | One of the [events](#the-events) happened just now. `fight` is how it left the fighters: their health, and whether they are alive |
| `leave()` | The fight is over: disappear within `fight.fade_ms`. `element` is removed when the promise it returns is done |

`show`, `happen` and `leave` are optional. The rest is the same for every view and done by `combat.js`: loading the view, doing everything at the right time, and beginning a new view for every fight. The kit's [building blocks](../../../docs/guide/overlay.md#building-blocks-for-scripts) scale, fade and draw effects.

## The data

Every kind of fight is described in the same way ([`combat_overlay/description.py`](../src/tg_feature_cards/combat_overlay/description.py)). The state is sent after every step, and is enough to draw the fight from there; the events say what led to it. All times are seconds on the overlay's clock, which stands still while the fight is paused. In a boss fight, it starts with the sign-up. What doesn't apply is missing.

### The state

| Key | Value |
|-----|-------|
| `fight` | Another one for every fight |
| `view` | The view that draws it |
| `phase` | `sign_up`, `fight` or `over` |
| `outcome` | Only when `over`. Boss fight: `won`, `lost`, `time_up`, `draw`, `nobody` or `cancelled` |
| `headline`, `count` | Texts, filled in. Boss fight: from `[settings.boss_fight.overlay.texts]` |
| `time` | When the state was like this |
| `until` | When the phase ends, if that is known |
| `paused` | Whether the time stands still |
| `fighters` | Key → fighter. Those with the same role are in the order they joined. A key stays the same during the fight; it is no name to show |
| `detailed_fighters` | How many to show in detail, if the settings say so |
| `fade_ms` | How long the view may take to disappear |

A fighter:

| Key | Value |
|-----|-------|
| `name`, `image` | `image` is the character's, below `assets` |
| `side` | Who has the same number fights together. Boss fight: `0` are the viewers and allies, `1` is the boss |
| `role` | `fighter`, `ally` or `boss` |
| `label` | Shown before the name, e.g. of allies |
| `health`, `max_health`, `alive` | Once the fight has started |
| `acts` | `since` and `until` of the wait for the next action. Boss fights don't send it |
| `cards` | Key → card. Boss fights don't send it |

A card has `name`, `kind`, `image` and `color` (of its rarity), `cycling` and `reloading` (`since` and `until`, while it does), `used_up` (no uses left in this fight) and `burned` (a consumable that is gone for good). `acts` and `cards` are there for views of duels, which show how fast somebody is and what their cards do.

### The events

Each has `t` (when), `type`, and `fighter`: the key of who it happened to.

| `type` | Also has |
|--------|----------|
| `attack` | `by` (the attacker's key), `outcome` (`miss`, `blocked`, `hit` or `crit`), `amount` of damage, `health` after it |
| `damage` | `amount`, `health`: damage by a card's effect |
| `heal` | `amount`, `health` |
| `action` | `name`: the fighter used this action card, which is no weapon. What it does follows as events of its own |
| `saved` | `health`: a card set it |
| `capped` | `health`: their max health dropped below what they had |
| `joined` | Somebody joined late. The state that follows has them |
| `died` | |
