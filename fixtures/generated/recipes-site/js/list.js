"use strict";

(function () {
  const searchInput = document.getElementById("search");
  const filterButtons = Array.from(document.querySelectorAll(".filter-button"));
  const list = document.getElementById("recipe-list");
  const counter = document.getElementById("count");
  const emptyMessage = document.getElementById("empty");
  let activeCategory = "All";

  function matches(recipe, query) {
    const nameMatches = recipe.name.toLowerCase().includes(query);
    const categoryMatches = activeCategory === "All" || recipe.category === activeCategory;
    return nameMatches && categoryMatches;
  }

  function createCard(recipe, favourite) {
    const item = createElement("li", "card");
    const link = createElement("a", "card-link");
    link.href = "recipe.html?id=" + encodeURIComponent(recipe.id);

    const image = createElement("img", "card-image");
    image.src = recipe.image;
    image.alt = "Illustration of " + recipe.name;
    image.width = 400;
    image.height = 300;

    const body = createElement("div", "card-body");
    const title = createElement("h2", "card-title", recipe.name);
    if (favourite) {
      const star = createElement("span", "fav-star", "★");
      star.title = "Favourite";
      title.append(" ", star);
    }

    const meta = createElement("p", "card-meta");
    meta.append(
      createElement("span", "tag", recipe.category),
      createElement("span", "minutes", recipe.minutes + " min")
    );

    body.append(title, meta);
    link.append(image, body);
    item.append(link);
    return item;
  }

  function render() {
    const query = searchInput.value.trim().toLowerCase();
    const favourites = getFavourites();
    const visible = window.RECIPES.filter(function (recipe) {
      return matches(recipe, query);
    });
    list.replaceChildren.apply(list, visible.map(function (recipe) {
      return createCard(recipe, favourites.includes(recipe.id));
    }));
    counter.textContent = pluralizeRecipes(visible.length);
    emptyMessage.hidden = visible.length > 0;
  }

  function selectCategory(button) {
    activeCategory = button.dataset.category;
    filterButtons.forEach(function (other) {
      other.setAttribute("aria-pressed", String(other === button));
    });
    render();
  }

  searchInput.addEventListener("input", render);
  filterButtons.forEach(function (button) {
    button.addEventListener("click", function () {
      selectCategory(button);
    });
  });
  window.addEventListener("pageshow", render);
  render();
})();
