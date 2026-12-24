// Loadout edits as pure functions, shared by drag and drop and the buttons of the cards page.
//
// A loadout maps a slot group id to the equipped card ids, in order. The page shows each group
// as `amount` cells; a card covers `size` of them. The server checks every rule again when the
// loadout is saved: these checks only decide which moves the page offers.
//
// Rules (an object passed to every function):
//   groups  the active character's slot groups ({ id, name, amount, kinds })
//   cards   card id -> card ({ id, kind, equipable, size, ... }), every card the player owns.
//           Cards that aren't equipable (characters) never go into a group.
//   owned   card id -> copies owned; without it, there are enough copies of every card
//
// A drag starts at a source and ends on a target:
//   source  { cardId }                        a card from the inventory
//           { cardId, group, index }          an equipped card
//   target  { group, index }                  an equipped card's cell
//           { group, index: null }            an empty cell of the group
//           { inventory: true }               the inventory: unequips
// Other keys in a target are ignored.

export const copy = (loadout) => JSON.parse(JSON.stringify(loadout || {}));

export const sizeOf = (rules, cardId) => rules.cards[cardId]?.size || 1;

export const usedIn = (rules, loadout, group) =>
  (loadout[group.id] || []).reduce((sum, id) => sum + sizeOf(rules, id), 0);

export function countEquipped(loadout) {
  const counts = {};
  for (const ids of Object.values(loadout)) for (const id of ids) counts[id] = (counts[id] || 0) + 1;
  return counts;
}

export const freeCopies = (rules, loadout, cardId) =>
  !rules.owned ? Infinity : (rules.owned[cardId] || 0) - (countEquipped(loadout)[cardId] || 0);

// Whether the page allows this loadout: kinds, capacity and owned copies. Cards the page knows
// nothing about (no longer owned) are left to the server.
export function allowed(rules, loadout) {
  for (const group of rules.groups) {
    for (const id of loadout[group.id] || []) {
      const card = rules.cards[id];
      if (card && !card.equipable) return false;
      if (card && group.kinds.length > 0 && !group.kinds.includes(card.kind)) return false;
    }
    if (usedIn(rules, loadout, group) > group.amount) return false;
  }
  if (!rules.owned) return true;
  for (const [id, count] of Object.entries(countEquipped(loadout))) {
    if (rules.cards[id] && count > (rules.owned[id] || 0)) return false;
  }
  return true;
}

// The loadout after dropping `source` on `target`, or null if that drop is not allowed or
// changes nothing.
//
// - On the inventory: an equipped card is unequipped.
// - On an empty cell: the card goes to the end of the group (cards always sit side by side).
// - On a card of the same group: the dragged card moves to that card's position.
// - On a card of another group: the dragged card goes in before it if the group has room;
//   otherwise the two swap places (a card from the inventory replaces it, and the replaced
//   card goes back to the inventory).
export function applyDrop(rules, loadout, source, target) {
  const fromSlot = source.group != null;
  if (target.inventory) {
    if (!fromSlot) return null;
    const next = copy(loadout);
    next[source.group].splice(source.index, 1);
    return next;
  }
  if (fromSlot && source.group === target.group && source.index === target.index) return null;

  const candidates = [];
  // Insert (or move) the dragged card.
  candidates.push(() => {
    const next = copy(loadout);
    if (fromSlot) next[source.group].splice(source.index, 1);
    const list = (next[target.group] ||= []);
    const at = target.index == null ? list.length : Math.min(target.index, list.length);
    list.splice(at, 0, source.cardId);
    return next;
  });
  // Swap with the card that was dropped on.
  if (target.index != null && !(fromSlot && source.group === target.group)) {
    candidates.push(() => {
      const next = copy(loadout);
      const replaced = next[target.group][target.index];
      next[target.group][target.index] = source.cardId;
      if (fromSlot) next[source.group][source.index] = replaced;
      return next;
    });
  }

  const before = JSON.stringify(loadout);
  for (const build of candidates) {
    const next = build();
    if (JSON.stringify(next) !== before && allowed(rules, next)) return next;
  }
  return null;
}

// Whether the dragged card can go anywhere into this group.
export function canDropInto(rules, loadout, source, group) {
  const length = (loadout[group.id] || []).length;
  for (let index = -1; index < length; index++) {
    const target = { group: group.id, index: index < 0 ? null : index };
    if (applyDrop(rules, loadout, source, target)) return true;
  }
  return false;
}

// The group's cells in order: one per card (covering `size` cells), then the empty ones.
export function cellsOf(rules, loadout, group) {
  const cells = (loadout[group.id] || []).map((cardId, index) => ({ cardId, index, span: sizeOf(rules, cardId) }));
  const empty = Math.max(0, group.amount - usedIn(rules, loadout, group));
  for (let i = 0; i < empty; i++) cells.push({ cardId: null, index: null, span: 1 });
  return cells;
}

// Where a card shown for one group stands: how it can get there, or why it can't.
//
//   { source, free, reason, replace }
//   source   what equipping it moves: { cardId }, or an equipped copy { cardId, group, index }
//            if none is free
//   free     whether a copy is unequipped
//   reason   null if it simply fits, else why not
//   replace  the positions in the group whose card it could take the place of (or swap with)
export function placement(rules, loadout, cardId, group) {
  const free = freeCopies(rules, loadout, cardId) > 0;
  const elsewhere = rules.groups.filter((g) => g.id !== group.id && loadout[g.id]?.includes(cardId));
  const source = free || elsewhere.length === 0 ? { cardId }
    : { cardId, group: elsewhere[0].id, index: loadout[elsewhere[0].id].indexOf(cardId) };
  const movable = free || elsewhere.length > 0;
  const size = sizeOf(rules, cardId);
  const left = Math.max(0, group.amount - usedIn(rules, loadout, group));
  const slots = (n) => (n === 1 ? "1 slot" : `${n} slots`);
  const owned = rules.owned?.[cardId];
  const copies = owned === 1 ? "Your only copy is" : `All ${owned} copies are`;

  let reason = null;
  if (size > group.amount) reason = `Needs ${slots(size)}, ${group.name} has ${group.amount}`;
  else if (!movable) reason = `${copies} already here`;
  else if (!free) {
    const users = rules.groups.filter((g) => loadout[g.id]?.includes(cardId));
    reason = `${copies} in ${users.map((g) => g.name).join(" and ")}`;
  }
  else if (size > left) reason = `Needs ${slots(size)}, ${left} free`;

  const replace = !movable || size <= left ? []
    : (loadout[group.id] || []).flatMap((id, index) =>
        id !== cardId && applyDrop(rules, loadout, source, { group: group.id, index }) ? [index] : []);
  return { source, free, reason, replace };
}

// A loadout made for other slot groups (another character's, or from before the catalog changed)
// put into these: every card stays in its group if it can, else it goes into the first one that
// takes it. Cards that fit nowhere or that the page doesn't know are left out.
export function refit(rules, loadout) {
  const next = Object.fromEntries(rules.groups.map((group) => [group.id, []]));
  const put = (id, group) => {
    const list = next[group.id];
    list.push(id);
    if (rules.cards[id] && allowed(rules, next)) return true;
    list.pop();
    return false;
  };
  const left = [];
  for (const [groupId, ids] of Object.entries(loadout)) {
    const group = rules.groups.find((g) => g.id === groupId);
    for (const id of ids) if (!group || !put(id, group)) left.push(id);
  }
  for (const id of left) rules.groups.some((group) => put(id, group));
  return next;
}

export const accepts = (group, card) => card.equipable && (group.kinds.length === 0 || group.kinds.includes(card.kind));
