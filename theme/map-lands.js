// Deep links use the same land buttons as a reader selecting a region on the chart.
const landButtons = document.querySelectorAll('#lands button.chip');
for (const button of landButtons) {
  const slug = button.textContent.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  button.id = 'land-' + slug;
}
function openLinkedLand() {
  const button = document.getElementById(location.hash.slice(1));
  if (button && button.matches('#lands button.chip')) button.click();
}
openLinkedLand();
addEventListener('hashchange', openLinkedLand);

const atlasData = document.getElementById('atlas-returns');
const fromAtlas = new URLSearchParams(location.search).get('from');
if (atlasData && fromAtlas) {
  const lands = JSON.parse(atlasData.textContent);
  if (Object.hasOwn(lands, fromAtlas)) {
    const [name, destination] = lands[fromAtlas];
    const link = document.getElementById('map-return');
    link.textContent = 'Back to ' + name.replace(/^The /, 'the ') + ' in the atlas';
    link.href = '../' + destination;
  }
}
