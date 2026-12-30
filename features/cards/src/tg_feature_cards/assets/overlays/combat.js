// The combat overlay (/o/cards/combat): shows fights, whatever kind of fight it is. This script
// follows what happens and when; what it looks like is up to a view, views/<view>.js, which the
// state names. To make one of your own, see features/cards/docs/combat-overlay.md:
//
//   export function start({ element, fight, assets, clock }) {
//     return {
//       expect(event, fight) {},  // something will happen in a moment, at clock time event.t
//       show(fight) {},           // the whole state of the fight, whenever anything has changed
//       happen(event, fight) {},  // something happened right now; `fight` is how it left things
//       leave() {},               // disappear, within fight.fade_ms
//     };
//   }

class Show {
  #view;
  #clock;
  #element;
  #fight; // what is shown: changed by events, replaced by every new state
  #over = false;

  static async begin(module, element, fight, assets, clock) {
    const first = structuredClone(fight);
    const view = (await module.start({ element, fight: first, assets, clock })) ?? {};
    return new Show(view, element, first, clock);
  }

  constructor(view, element, fight, clock) {
    this.id = fight.fight;
    this.#clock = clock;
    this.#element = element;
    this.#fight = fight;
    this.#view = view;
  }

  // Events change what is shown at the moment they happened; the state that came with them
  // follows right after, so nothing is wrong for long, whatever an event left out.
  follow(fight, events) {
    for (const event of events) {
      this.#view.expect?.(event, this.#fight);
      this.#at(event.t, () => this.#happen(event));
    }
    this.#at(fight.time, () => {
      this.#fight = structuredClone(fight);
      this.#view.show?.(this.#fight);
    });
  }

  async leave() {
    this.#over = true;
    try {
      await this.#view.leave?.();
    } finally {
      this.#element.remove();
    }
  }

  #at(time, run) {
    this.#clock.at(time, () => this.#over || run());
  }

  #happen(event) {
    const fighter = this.#fight.fighters[event.fighter];
    if (!fighter) return; // they have just joined: the state follows
    if (event.health !== undefined && fighter.max_health) fighter.health = event.health;
    if (event.type === "died") fighter.alive = false;
    this.#view.happen?.(event, this.#fight);
  }
}

export async function start({ element, state: first, assets, clock }) {
  let show = null;

  const update = async (state, events) => {
    if (show && show.id === state.fight) {
      show.follow(state, events);
      return;
    }
    show?.leave().catch(console.error); // meanwhile, the next one may begin
    show = null;
    if (!state.fight) return;
    const view = await import(`${assets}/overlays/views/${state.view}.js`);
    const place = document.createElement("div");
    Object.assign(place.style, { position: "absolute", inset: 0 });
    element.append(place);
    try {
      show = await Show.begin(view, place, state, assets, clock);
    } catch (error) {
      place.remove(); // the next change is another chance
      throw error;
    }
  };

  await update(first, []);
  return { update };
}
