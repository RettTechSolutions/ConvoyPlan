/**
 * Action für `<img>`: Die Adresse kommt erst aus einem Abruf mit Anmeldung
 * (`blob:`) oder gilt sofort. Beim Wechsel und Aushängen wird die alte
 * `blob:`-Adresse freigegeben; schlägt der Abruf fehl, bekommt das Bild `.fehlt`.
 */
export function geschuetztesBild(holen: (id: string) => string | Promise<string>) {
	return (img: HTMLImageElement, bildId: string) => {
		let url: string | null = null;
		let aktiv = true;
		const freigeben = (u: string | null) => {
			if (u?.startsWith('blob:')) URL.revokeObjectURL(u);
		};
		async function laden(id: string) {
			try {
				const neu = await holen(id);
				if (!aktiv) return freigeben(neu);
				freigeben(url);
				url = neu;
				img.classList.remove('fehlt');
				img.src = neu;
			} catch {
				img.classList.add('fehlt');
			}
		}
		laden(bildId);
		return {
			update: laden,
			destroy() {
				aktiv = false;
				freigeben(url);
			}
		};
	};
}
