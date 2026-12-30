export function start({ element, state }) {
  const update = (next) => { element.textContent = next.text ?? ""; };
  update(state);
  return { update };
}
