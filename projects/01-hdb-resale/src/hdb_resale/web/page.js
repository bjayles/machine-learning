// The demo page's behaviour: fill the form's choices, send the flat to the API, show
// the answer. It only knows the API's contract, nothing about the model.

const form = document.getElementById("flat");
const result = document.getElementById("result");
const problem = document.getElementById("problem");
const extras = document.querySelectorAll("[data-extra]");
const NUMBERS = ["floor", "floor_area_sqm", "asking_price", "lease_start_year"];
const VERDICTS = {
  fair: "Within the usual range for similar flats",
  high: "Above the usual range for similar flats",
  low: "Below the usual range for similar flats",
};
const dollars = (amount) => "S$" + Math.round(amount).toLocaleString("en-SG");
const percent = (share) => Math.round(100 * share) + "%";
let places = {}; // each street's blocks

// 1. When the page opens: ask the API for the choices and the model's facts
async function prepare() {
  const options = await (await fetch("form-options")).json();
  places = options.places;
  addOptions(document.getElementById("streets"), Object.keys(places));
  for (const name of ["flat_type", "flat_model", "town"]) {
    addOptions(form.elements[name], options[name]);
  }
  const facts = {
    ...options.model,
    share: percent(options.share),
    test_coverage: percent(options.test_coverage),
  };
  for (const place of document.querySelectorAll("[data-info]")) {
    place.textContent = facts[place.dataset.info];
  }
}

function addOptions(list, values) {
  list.append(...values.map((value) => new Option(value, value)));
}

// 2. When the street changes: suggest its blocks
form.elements.street.addEventListener("input", (event) => {
  const street = event.target.value.trim().toUpperCase();
  const blocks = document.getElementById("blocks");
  blocks.replaceChildren();
  addOptions(blocks, places[street] ?? []);
});

// Another place: what was entered for the previous one no longer applies
for (const name of ["street", "block"]) {
  form.elements[name].addEventListener("input", () => {
    for (const extra of extras) {
      extra.hidden = true;
      form.elements[extra.dataset.extra].value = "";
    }
  });
}

// Any change: the answer on screen is about another flat
form.addEventListener("input", () => { result.hidden = true; });

// 3. When the buyer clicks "Check": send the flat, show the answer or what to fix
form.addEventListener("submit", async (event) => {
  event.preventDefault(); // stay on the page
  clearErrors();
  result.hidden = true;

  // The contract's fields, leaving out the empty ones
  const flat = {};
  for (const [name, value] of new FormData(form)) {
    if (value !== "") flat[name] = NUMBERS.includes(name) ? Number(value) : value;
  }

  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const response = await fetch("estimate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(flat),
    });
    const reply = await response.json();
    if (response.ok) showAnswer(reply, flat.asking_price);
    else showErrors(reply.errors);
  } catch {
    problem.textContent = "Something went wrong. Please try again.";
  } finally {
    button.disabled = false;
  }
});

function showAnswer(reply, asking) {
  const { low, high } = reply.price_range;
  document.getElementById("verdict").textContent =
    reply.verdict ? `${dollars(asking)}: ${VERDICTS[reply.verdict].toLowerCase()}` : "Usual range for similar flats";
  document.getElementById("estimate").textContent = dollars(reply.estimate);
  document.getElementById("range").textContent = `${dollars(low)} to ${dollars(high)}`;

  // The line runs one range width beyond each end; an asking price further out sits at its edge
  const width = high - low;
  const position = (amount) => Math.min(100, Math.max(0, (100 * (amount - low + width)) / (3 * width)));
  const band = document.getElementById("band");
  band.style.left = position(low) + "%";
  band.style.width = position(high) - position(low) + "%";
  const mark = document.getElementById("asking");
  mark.hidden = !reply.verdict;
  mark.style.left = position(asking ?? low) + "%";

  const precision = document.getElementById("precision");
  precision.hidden = reply.location_level === "block";
  precision.textContent = reply.location_level === "street"
    ? "No recent sale in this block: the estimate rests on its street, so it is less precise."
    : "No recent sale on this street: the estimate rests on its town, so it is less precise.";

  result.hidden = false;
  result.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function showErrors(errors) {
  for (const { field, message } of errors) {
    // An unknown street needs both its town and the block's lease start year
    const needed = field === "town" ? ["town", "lease_start_year"] : [field];
    for (const extra of extras) {
      if (needed.includes(extra.dataset.extra)) extra.hidden = false;
    }
    const place = document.querySelector(`.error[data-for="${CSS.escape(field)}"]`);
    (place ?? problem).textContent = message;
  }
  form.elements[errors[0].field]?.focus();
}

function clearErrors() {
  for (const message of document.querySelectorAll(".error")) message.textContent = "";
}

prepare().catch(() => {
  problem.textContent = "The page couldn't load its choices. Please reload it.";
});
