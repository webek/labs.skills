import type { Dict } from "../../i18n";

/** Translations shared by the mockups view and its dialogs. */
export const dict: Dict = {
  pl: {
    heading: "Makiety", screens: "Ekrany", commentMode: "Tryb komentowania", commentOn: "Kliknij miejsce na ekranie, aby dodać uwagę.",
    noScreens: "Prototyp jeszcze nie powstał (docs/04-ux/prototype/). Uwagi można dodawać, gdy pojawią się ekrany.",
    selectScreen: "Wybierz ekran z listy.", newFeedback: "Nowa uwaga", comment: "Uwaga", covers: "Dotyczy",
    coversHint: "ID oddzielone przecinkami, np. UC-001, UC-002", anchor: "Położenie", feedback: "Uwagi do makiet",
    id: "ID", screen: "Ekran", author: "Autor", created: "Utworzono", resolution: "Rozwiązanie", reply: "Odpowiedź",
    noFeedback: "Brak uwag.", update: "Zapisz zmiany", openPrototype: "Otwórz w nowej karcie",
    fitContent: "Dopasuj do treści", fitUnavailable: "Ekran nie podaje swojej wysokości (skopiuj aktualny assets/device.js); ramka ma wysokość okna i można ją rozciągnąć za róg.",
    "st.open": "otwarta", "st.in-progress": "w toku", "st.fixed": "poprawiona", "st.rejected": "odrzucona", "st.closed": "zamknięta",
  },
  en: {
    heading: "Mockups", screens: "Screens", commentMode: "Comment mode", commentOn: "Click a spot on the screen to add feedback.",
    noScreens: "The prototype does not exist yet (docs/04-ux/prototype/). Feedback can be added once screens appear.",
    selectScreen: "Select a screen from the list.", newFeedback: "New feedback", comment: "Comment", covers: "Covers",
    coversHint: "Comma-separated IDs, e.g. UC-001, UC-002", anchor: "Position", feedback: "Mockup feedback",
    id: "ID", screen: "Screen", author: "Author", created: "Created", resolution: "Resolution", reply: "Reply",
    noFeedback: "No feedback.", update: "Save changes", openPrototype: "Open in a new tab",
    fitContent: "Fit to content", fitUnavailable: "The screen does not report its height (copy the current assets/device.js); the frame uses the window height and can be resized from its corner.",
    "st.open": "open", "st.in-progress": "in progress", "st.fixed": "fixed", "st.rejected": "rejected", "st.closed": "closed",
  },
};
