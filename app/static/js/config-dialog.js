const confirmation = document.getElementById("config-confirmation");

if (typeof confirmation?.showModal === "function") {
  let pendingForm;

  for (const form of document.querySelectorAll("form[data-confirm]")) {
    form.onsubmit = event => {
      event.preventDefault();
      pendingForm = form;
      confirmation.returnValue = "cancel";
      document.getElementById("confirmation-text").textContent = form.dataset.confirm;
      confirmation.showModal();
    };
  }

  confirmation.addEventListener("close", () => {
    const form = pendingForm;
    pendingForm = null;
    // The original submit event already validated the form.
    if (confirmation.returnValue === "confirm") form?.submit();
  });
}
