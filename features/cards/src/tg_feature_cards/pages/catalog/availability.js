// What players can do with a card: set on rarities, and on cards that differ from their rarity
// (Availability in domain/cards.py). Bosses, their allies and the admin tools use every card.

export const AVAILABILITY = [
  ["normal", "Own and use it"],
  ["trophy", "Only own it (trophy)"],
  ["unobtainable", "Nothing (unobtainable)"],
];

export const availabilityOf = (card, rarities) =>
  card.availability || rarities?.[card.rarity]?.availability || "normal";
