// Where the goods should go (D-180), said as a person says it: a few letters are typed, and the
// place is taken from the list that comes.

/** `scope`: the page or the form that has the field. A place that is chosen already is changed. With
 * its whole name typed, in either language, the place stands first. */
export async function choosePlace(scope, name) {
  const chosen = scope.locator('[data-place-chosen]').first();
  // The form may come only when it is opened.
  await scope.locator('[data-place-chosen], [data-place-finder]').first().waitFor();
  if (await chosen.count()) await chosen.getByRole('button').click();
  const finder = scope.locator('[data-place-finder]').first();
  await finder.locator('input[type=search]').fill(name);
  await finder.locator('li button').first().click();
  await chosen.waitFor();
}
