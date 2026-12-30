/** The arrow of a button. It slides the way it points when the button is hovered. */
export function Arrow({ back = false }: { back?: boolean }) {
  return <span aria-hidden className={back ? "arrow arrow--back" : "arrow"}>{back ? "←" : "→"}</span>;
}
