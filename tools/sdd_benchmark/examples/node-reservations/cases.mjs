const input = JSON.parse((await import('node:fs')).readFileSync(0, 'utf8'));
const app = await import('/app/reservations.mjs');
const output = input.map(({operation, seats, seat}) => {
  const prior = Object.freeze(seats);
  try {
    const observed = app[operation](prior, seat);
    return {observed, distinct: observed !== prior, prior};
  } catch (error) {
    return {error: String(error)};
  }
});
console.log(JSON.stringify(output));
