"""Tkinter front-end for the NFS13 Addon Maker CLI."""
from __future__ import annotations

import queue
import subprocess
import sys
import threading
from pathlib import Path
import re

from .addon_project import load_existing_addon
from .game_data import Manufacturer, custom_manufacturer_id, load_manufacturers
from .destinations import resolve_output_directory, suggested_addon_folder_name

DEFAULT_GAME_DIR = Path(r"D:\EA\Need for Speed(TM) Most Wanted")
CUSTOM_OPTION = "Custom — marque absente du jeu"

VEHICLE_CLASS_OPTIONS = {
    "Hériter du donneur": "inherit",
    "Exotic": "Exotic",
    "Sports": "Sports",
    "Muscle": "Muscle",
    "Race": "Race",
    "SUV": "SUV",
    "Everyday": "Everyday",
}
TRANSMISSION_OPTIONS = {
    "Propulsion (RWD)": "RWD",
    "Intégrale (AWD)": "AWD",
    "Traction (FWD)": "FWD",
}
TIRE_PROFILE_OPTIONS = {
    "Série / Sport": "series_sport",
    "Super-Sport": "super_sport",
    "Hypercar / Track": "hypercar_track",
}


def main() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as exc:  # pragma: no cover - depends on platform Tk build
        print(f"Tkinter is not available in this Python installation: {exc}", file=sys.stderr)
        return 2

    root = tk.Tk()
    root.title("NFS13 Addon Maker — REPLACE → ADDON")
    root.geometry("1000x1050")
    root.minsize(850, 900)

    fields: dict[str, tk.StringVar] = {}

    def var(key: str, initial: str = "") -> tk.StringVar:
        fields[key] = tk.StringVar(value=initial)
        return fields[key]

    work_queue: queue.Queue[tuple[str, object]] = queue.Queue()
    manufacturer_by_label: dict[str, Manufacturer] = {}
    native_manufacturer_ids: set[int] = set()
    existing_project: dict[str, object] = {}

    outer = ttk.Frame(root, padding=12)
    outer.pack(fill="both", expand=True)

    heading = ttk.Frame(outer)
    heading.pack(fill="x", pady=(0, 10))
    ttk.Label(heading, text="NFS13 Addon Maker", font=("Segoe UI", 17, "bold")).pack(anchor="w")
    ttk.Label(
        heading,
        text="Conversion initiale basée sur le profil PC retail V4 validé. Analyse avant écriture recommandée.",
        wraplength=900,
    ).pack(anchor="w", pady=(3, 0))

    source_box = ttk.LabelFrame(outer, text="Bundles REPLACE source", padding=10)
    source_box.pack(fill="x", pady=(0, 8))
    source_box.columnconfigure(1, weight=1)

    def add_path_row(parent, row: int, label: str, key: str, filetypes: list[tuple[str, str]]) -> None:
        ttk.Label(parent, text=label, width=13).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(parent, textvariable=var(key)).grid(row=row, column=1, sticky="ew", pady=4)

        def browse() -> None:
            value = filedialog.askopenfilename(title=label, filetypes=filetypes)
            if value:
                fields[key].set(value)

        ttk.Button(parent, text="Parcourir…", command=browse).grid(row=row, column=2, padx=(8, 0), pady=4)

    bndl_types = [("Vehicle BNDL", "*.BNDL"), ("Tous les fichiers", "*.*")]
    add_path_row(source_box, 0, "HI BNDL", "hi", bndl_types)
    add_path_row(source_box, 1, "LO BNDL", "lo", bndl_types)
    existing_addon_button = ttk.Button(
        source_box,
        text="Ouvrir un ADDON déjà généré…",
        command=lambda: open_existing_addon(),
    )
    existing_addon_button.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))

    maker_source_box = ttk.LabelFrame(outer, text="Constructeurs du jeu de base", padding=10)
    maker_source_box.pack(fill="x", pady=(0, 8))
    maker_source_box.columnconfigure(1, weight=1)
    game_dir_initial = str(DEFAULT_GAME_DIR) if DEFAULT_GAME_DIR.is_dir() else ""
    ttk.Label(maker_source_box, text="Dossier du jeu", width=13).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
    ttk.Entry(maker_source_box, textvariable=var("game_dir", game_dir_initial)).grid(row=0, column=1, sticky="ew", pady=4)

    identity_box = ttk.LabelFrame(outer, text="Identité ADDON", padding=10)
    identity_box.pack(fill="x", pady=(0, 8))
    identity_box.columnconfigure(1, weight=1)
    identity_box.columnconfigure(3, weight=1)

    def add_entry(parent, row: int, col: int, label: str, key: str, initial: str = "", width: int = 24) -> ttk.Entry:
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(0, 6), pady=4)
        entry = ttk.Entry(parent, textvariable=var(key, initial), width=width)
        entry.grid(row=row, column=col + 1, sticky="ew", padx=(0, 12), pady=4)
        return entry

    add_entry(identity_box, 0, 0, "Nouvel ID véhicule", "vehicle_id", "2000000100")
    add_entry(identity_box, 0, 2, "Donneur NFS13Fix", "donor_id", "")

    ttk.Label(identity_box, text="Constructeur (marque — ID)").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=4)
    manufacturer_var = var("manufacturer_selection", "")
    manufacturer_combo = ttk.Combobox(identity_box, textvariable=manufacturer_var, state="readonly")
    manufacturer_combo.grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=4)
    custom_name_label = ttk.Label(identity_box, text="Nom de marque custom")
    custom_name_label.grid(row=1, column=2, sticky="w", padx=(0, 6), pady=4)
    custom_name_entry = ttk.Entry(identity_box, textvariable=var("manufacturer_name", ""))
    custom_name_entry.grid(row=1, column=3, sticky="ew", pady=4)
    custom_id_var = tk.StringVar(value="ID auto")
    ttk.Label(identity_box, text="ID custom calculé").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=4)
    custom_id_entry = ttk.Entry(identity_box, textvariable=custom_id_var, state="readonly")
    custom_id_entry.grid(row=2, column=1, sticky="ew", padx=(0, 12), pady=4)
    add_entry(identity_box, 2, 2, "Année", "year", "")
    add_entry(identity_box, 3, 0, "Nom du modèle", "model", "")
    ttk.Label(identity_box, text="Description").grid(row=3, column=2, sticky="w", padx=(0, 6), pady=4)
    ttk.Entry(identity_box, textvariable=var("description")).grid(row=3, column=3, sticky="ew", pady=4)
    ttk.Label(identity_box, text="Catégorie / Classe").grid(row=4, column=0, sticky="w", padx=(0, 6), pady=4)
    vehicle_class_var = var("vehicle_class", "Hériter du donneur")
    vehicle_class_combo = ttk.Combobox(
        identity_box,
        textvariable=vehicle_class_var,
        values=list(VEHICLE_CLASS_OPTIONS),
        state="readonly",
    )
    vehicle_class_combo.grid(row=4, column=1, sticky="ew", padx=(0, 12), pady=4)
    ttk.Label(
        identity_box,
        text="Hériter du donneur conserve sa catégorie ; une classe choisie est enregistrée comme métadonnée ADDON.",
        wraplength=900,
    ).grid(row=5, column=0, columnspan=4, sticky="w", pady=(4, 0))
    ttk.Label(
        identity_box,
        text="Donneur NFS13Fix vide = ID du véhicule REPLACE détecté automatiquement dans les bundles source.",
        wraplength=900,
    ).grid(row=6, column=0, columnspan=4, sticky="w", pady=(2, 0))

    performance_box = ttk.LabelFrame(outer, text="Performances personnalisées — fiche technique unique", padding=10)
    performance_box.pack(fill="x", pady=(0, 8))
    performance_box.columnconfigure(1, weight=1)
    performance_box.columnconfigure(3, weight=1)
    add_entry(performance_box, 0, 0, "Puissance max (ch)", "power_hp", width=14)
    add_entry(performance_box, 0, 2, "Couple max (Nm)", "peak_torque_nm", width=14)
    add_entry(performance_box, 1, 0, "RPM couple max", "peak_torque_rpm", width=14)
    add_entry(performance_box, 1, 2, "RPM puissance max", "peak_power_rpm", width=14)
    add_entry(performance_box, 2, 0, "Régime max (RPM)", "redline_rpm", width=14)
    add_entry(performance_box, 2, 2, "Masse à vide (kg)", "mass_kg", width=14)
    add_entry(performance_box, 3, 0, "Vitesse max (km/h)", "top_speed_kmh", width=14)

    ttk.Label(performance_box, text="Transmission").grid(row=4, column=0, sticky="w", padx=(0, 6), pady=4)
    transmission_var = var("transmission", "Propulsion (RWD)")
    ttk.Combobox(
        performance_box,
        textvariable=transmission_var,
        values=list(TRANSMISSION_OPTIONS),
        state="readonly",
    ).grid(row=4, column=1, sticky="ew", padx=(0, 12), pady=4)
    ttk.Label(performance_box, text="Nombre de vitesses").grid(row=4, column=2, sticky="w", padx=(0, 6), pady=4)
    gear_count_var = var("gear_count", "6")
    ttk.Spinbox(
        performance_box,
        from_=4,
        to=8,
        increment=1,
        textvariable=gear_count_var,
        width=8,
        state="readonly",
    ).grid(row=4, column=3, sticky="w", pady=4)

    ttk.Label(performance_box, text="Profil d'adhérence / Pneus").grid(row=5, column=0, sticky="w", padx=(0, 6), pady=4)
    tire_profile_var = var("tire_profile", "Série / Sport")
    ttk.Combobox(
        performance_box,
        textvariable=tire_profile_var,
        values=list(TIRE_PROFILE_OPTIONS),
        state="readonly",
    ).grid(row=5, column=1, columnspan=3, sticky="ew", pady=4)

    ttk.Label(
        performance_box,
        text=(
            "Laisse les 7 champs numériques vides pour conserver la physique du REPLACE. "
            "S'ils sont tous renseignés, Générer l'ADDON applique le writer dynamique uniquement si "
            "l'inspecteur confirme les champs requis dans HI et LO. "
            "La catégorie est enregistrée dans addon.json ; Transmission, nombre de vitesses et pneus "
            "restent des aperçus et ne sont pas écrits. Le 0–100 et le Rollout restent inchangés."
        ),
        wraplength=900,
        justify="left",
    ).grid(row=6, column=0, columnspan=4, sticky="w", pady=(6, 0))

    output_box = ttk.LabelFrame(outer, text="Destination", padding=10)
    output_box.pack(fill="x", pady=(0, 8))
    output_box.columnconfigure(1, weight=1)
    ttk.Label(output_box, text="Dossier ADDON", width=16).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
    output_entry = ttk.Entry(output_box, textvariable=var("output"))
    output_entry.grid(row=0, column=1, sticky="ew", pady=4)

    def browse_output() -> None:
        parent = filedialog.askdirectory(title="Choisir le dossier parent du nouvel ADDON")
        if parent:
            model = fields["model"].get().strip() or "VEHICLE"
            vehicle_id = fields["vehicle_id"].get().strip() or "NEW_ID"
            fields["output"].set(str(Path(parent) / suggested_addon_folder_name(model, vehicle_id)))

    browse_output_button = ttk.Button(output_box, text="Choisir…", command=browse_output)
    browse_output_button.grid(row=0, column=2, padx=(8, 0), pady=4)

    auto_install_var = tk.BooleanVar(value=False)
    manual_output_before_install = {"value": ""}
    ttk.Checkbutton(
        output_box,
        text="Générer directement dans le dossier mods de NFS13Fix",
        variable=auto_install_var,
        command=lambda: toggle_auto_install(),
    ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 2))

    mods_dir_initial = str(Path(game_dir_initial) / "mods") if game_dir_initial else ""
    ttk.Label(output_box, text="Dossier mods", width=13).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
    mods_dir_entry = ttk.Entry(output_box, textvariable=var("mods_dir", mods_dir_initial))
    mods_dir_entry.grid(row=2, column=1, sticky="ew", pady=4)

    def browse_mods_directory() -> None:
        selected = filedialog.askdirectory(title="Choisir le dossier mods utilisé par NFS13Fix")
        if selected:
            fields["mods_dir"].set(selected)
            if auto_install_var.get():
                refresh_auto_destination()

    browse_mods_button = ttk.Button(output_box, text="Parcourir…", command=browse_mods_directory)
    browse_mods_button.grid(row=2, column=2, padx=(8, 0), pady=4)

    overwrite_existing_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(
        output_box,
        text="Mettre à jour un ADDON existant (remplacer entièrement son dossier)",
        variable=overwrite_existing_var,
    ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))

    def refresh_auto_destination() -> None:
        mods_dir = fields["mods_dir"].get().strip()
        if not mods_dir:
            return
        current_name = Path(fields["output"].get()).name if fields["output"].get().strip() else ""
        if not current_name:
            model = fields["model"].get().strip() or "VEHICLE"
            vehicle_id = fields["vehicle_id"].get().strip() or "NEW_ID"
            current_name = suggested_addon_folder_name(model, vehicle_id)
        fields["output"].set(str(Path(mods_dir).expanduser() / current_name))

    def toggle_auto_install() -> None:
        if auto_install_var.get():
            if not fields["mods_dir"].get().strip():
                auto_install_var.set(False)
                messagebox.showwarning(
                    "Dossier mods manquant",
                    "Indique le dossier mods de NFS13Fix avant d'activer l'installation automatique.",
                )
                return
            manual_output_before_install["value"] = fields["output"].get().strip()
            output_entry.configure(state="readonly")
            browse_output_button.configure(state="disabled")
            mods_dir_entry.configure(state="normal")
            browse_mods_button.configure(state="normal")
            refresh_auto_destination()
        else:
            output_entry.configure(state="normal")
            browse_output_button.configure(state="normal")
            fields["output"].set(manual_output_before_install["value"])
            mods_dir_entry.configure(state="disabled")
            browse_mods_button.configure(state="disabled")

    fields["mods_dir"].trace_add("write", lambda *_: refresh_auto_destination() if auto_install_var.get() else None)
    mods_dir_entry.configure(state="disabled")
    browse_mods_button.configure(state="disabled")

    action_row = ttk.Frame(outer)
    action_row.pack(fill="x", pady=(0, 8))
    progress = ttk.Progressbar(action_row, mode="indeterminate", length=160)
    progress.pack(side="right", padx=(8, 0))
    status = tk.StringVar(value="Prêt. Charge les constructeurs du jeu, puis analyse les bundles.")
    ttk.Label(action_row, textvariable=status).pack(side="left", fill="x", expand=True)

    result_box = ttk.LabelFrame(outer, text="Rapport / sortie", padding=8)
    result_box.pack(fill="both", expand=True)
    result = tk.Text(result_box, wrap="none", height=16, font=("Consolas", 9), undo=False)
    y_scroll = ttk.Scrollbar(result_box, orient="vertical", command=result.yview)
    x_scroll = ttk.Scrollbar(result_box, orient="horizontal", command=result.xview)
    result.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
    result.grid(row=0, column=0, sticky="nsew")
    y_scroll.grid(row=0, column=1, sticky="ns")
    x_scroll.grid(row=1, column=0, sticky="ew")
    result_box.rowconfigure(0, weight=1)
    result_box.columnconfigure(0, weight=1)

    buttons: list[ttk.Button] = []

    def update_custom_controls(*_args) -> None:
        is_custom = manufacturer_var.get() == CUSTOM_OPTION
        custom_name_entry.configure(state="normal" if is_custom else "disabled")
        custom_id_entry.configure(state="readonly")
        if is_custom:
            name = fields["manufacturer_name"].get().strip()
            try:
                custom_id_var.set(f"{custom_manufacturer_id(name, native_manufacturer_ids)} (0x{custom_manufacturer_id(name, native_manufacturer_ids):08X})" if name else "Saisi le nom de marque")
            except ValueError:
                custom_id_var.set("Nom invalide")
        else:
            custom_id_var.set("Non utilisé")

    manufacturer_var.trace_add("write", update_custom_controls)
    fields["manufacturer_name"].trace_add("write", update_custom_controls)

    def apply_manufacturers(makers: list[Manufacturer]) -> None:
        manufacturer_by_label.clear()
        for maker in makers:
            manufacturer_by_label[maker.label] = maker
        native_manufacturer_ids.clear()
        native_manufacturer_ids.update(maker.manufacturer_id for maker in makers)
        values = [maker.label for maker in makers] + [CUSTOM_OPTION]
        manufacturer_combo.configure(values=values)
        current = manufacturer_var.get()
        if current not in manufacturer_by_label and current != CUSTOM_OPTION:
            nissan = next((maker for maker in makers if maker.manufacturer_id == 126418), None)
            manufacturer_var.set(nissan.label if nissan else (makers[0].label if makers else CUSTOM_OPTION))
        update_custom_controls()

    def load_maker_list(show_message: bool = True) -> None:
        game_dir = fields["game_dir"].get().strip()
        if not game_dir:
            if show_message:
                messagebox.showwarning("Dossier du jeu", "Indique le dossier racine de Need for Speed: Most Wanted (2012).")
            return
        status.set("Lecture de VEHICLELIST.BNDL et UI/LANGUAGE/0001.BNDL…")
        progress.start(10)
        for button in buttons:
            button.configure(state="disabled")

        def worker() -> None:
            try:
                makers = load_manufacturers(game_dir)
                work_queue.put(("makers", makers))
            except Exception as exc:
                work_queue.put(("maker_error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def browse_game_dir() -> None:
        selected = filedialog.askdirectory(title="Sélectionner le dossier racine du jeu")
        if selected:
            previous_default_mods = str(Path(fields["game_dir"].get()) / "mods") if fields["game_dir"].get().strip() else ""
            current_mods = fields["mods_dir"].get().strip()
            fields["game_dir"].set(selected)
            if not current_mods or (previous_default_mods and Path(current_mods) == Path(previous_default_mods)):
                fields["mods_dir"].set(str(Path(selected) / "mods"))
            load_maker_list()

    browse_game_button = ttk.Button(maker_source_box, text="Parcourir…", command=browse_game_dir)
    browse_game_button.grid(row=0, column=2, padx=(8, 0), pady=4)
    load_makers_button = ttk.Button(maker_source_box, text="Charger la liste", command=load_maker_list)
    load_makers_button.grid(row=0, column=3, padx=(8, 0), pady=4)

    def parse_id(key: str, required: bool = True) -> str | None:
        value = fields[key].get().strip()
        if not value:
            if required:
                raise ValueError(f"Le champ '{key}' est obligatoire.")
            return None
        number = int(value, 0)
        if number <= 0 or number > 0xFFFFFFFF:
            raise ValueError(f"Le champ '{key}' doit être un uint32 positif.")
        return str(number)

    def selected_manufacturer() -> tuple[int, str | None]:
        selection = manufacturer_var.get()
        if selection == CUSTOM_OPTION:
            name = fields["manufacturer_name"].get().strip()
            if not name:
                raise ValueError("Saisis le nom de la marque dans le mode Custom.")
            return custom_manufacturer_id(name, native_manufacturer_ids), name
        maker = manufacturer_by_label.get(selection)
        if maker is None:
            raise ValueError("Charge la liste des constructeurs du jeu avant de générer l'ADDON.")
        return maker.manufacturer_id, None


    def open_existing_addon() -> None:
        folder = filedialog.askdirectory(title="Ouvrir un dossier ADDON déjà généré")
        if not folder:
            return
        try:
            project = load_existing_addon(folder)
        except Exception as exc:
            messagebox.showerror("ADDON invalide", str(exc))
            return

        manifest = project["manifest"]
        existing_project.clear()
        existing_project.update(project)
        fields["hi"].set(str(project["hi_path"]))
        fields["lo"].set(str(project["lo_path"]))
        fields["vehicle_id"].set(str(project["vehicle_id"]))
        fields["donor_id"].set(str(manifest.get("donorVehicleId", "")))
        fields["model"].set(str(manifest.get("model", "")))
        fields["description"].set(str(manifest.get("description", "")))
        fields["year"].set(str(manifest.get("year", "")))
        overwrite_existing_var.set(False)

        if auto_install_var.get():
            auto_install_var.set(False)
            toggle_auto_install()
        fields["output"].set(str(project["directory"]))

        manufacturer_name = manifest.get("manufacturerName")
        if manufacturer_name:
            manufacturer_var.set(CUSTOM_OPTION)
            fields["manufacturer_name"].set(str(manufacturer_name))
        else:
            manufacturer_id = manifest.get("manufacturerId")
            native = next(
                (maker for maker in manufacturer_by_label.values()
                 if maker.manufacturer_id == manufacturer_id),
                None,
            )
            if native:
                manufacturer_var.set(native.label)
                fields["manufacturer_name"].set("")
            else:
                manufacturer_var.set(CUSTOM_OPTION)
                fields["manufacturer_name"].set("")

        class_value = manifest.get("vehicleClass", "inherit")
        vehicle_class_var.set(
            next((label for label, value in VEHICLE_CLASS_OPTIONS.items() if value == class_value),
                 "Hériter du donneur")
        )

        configuration = project.get("vehicle_configuration", {})
        if isinstance(configuration, dict):
            transmission_var.set(
                next((label for label, value in TRANSMISSION_OPTIONS.items()
                      if value == configuration.get("transmission")),
                     "Propulsion (RWD)")
            )
            gear_count_var.set(str(configuration.get("gear_count", 6)))
            tire_profile_var.set(
                next((label for label, value in TIRE_PROFILE_OPTIONS.items()
                      if value == configuration.get("tire_profile")),
                     "Série / Sport")
            )

        performance_spec = project.get("performance_spec")
        for key in (
            "power_hp", "peak_torque_nm", "peak_torque_rpm", "peak_power_rpm",
            "redline_rpm", "mass_kg", "top_speed_kmh",
        ):
            fields[key].set("" if not performance_spec else str(performance_spec[key]))

        source_box.configure(text="ADDON existant ouvert — HI / LO")
        update_button.configure(state="normal")
        status.set(f"ADDON chargé : {manifest.get('model', 'véhicule')} — ID {project['vehicle_id']}.")
        result.delete("1.0", "end")
        result.insert("end", f"Dossier ADDON ouvert : {project['directory']}\n")
        result.insert("end", f"Fiche technique restaurée depuis : {project.get('performance_source', 'indisponible')}.\n")
        result.insert("end", "Le manifeste d'identité est conservé ; la mise à jour synchronise aussi custom_performance et les empreintes HI/LO dans addon.json.\n")
        if project.get("performance_fallback_error"):
            result.insert("end", "Relecture physique impossible : " + str(project["performance_fallback_error"]) + "\n")
        if not performance_spec:
            result.insert("end", "Aucune fiche technique complète n'a pu être relue. Vérifie le layout physique ou renseigne les 7 champs.\n")

    def build_arguments(mode: str) -> list[str]:
        if mode == "update-addon":
            addon_dir = existing_project.get("directory")
            if not addon_dir:
                raise ValueError("Ouvre d'abord un dossier ADDON existant.")
            args = [
                "-m", "nfs13_addon_maker", "update-addon",
                "--addon-dir", str(addon_dir),
            ]
            performance_fields = (
                ("power_hp", "--power-hp"),
                ("peak_torque_nm", "--peak-torque-nm"),
                ("peak_torque_rpm", "--peak-torque-rpm"),
                ("peak_power_rpm", "--peak-power-rpm"),
                ("redline_rpm", "--redline-rpm"),
                ("mass_kg", "--mass-kg"),
                ("top_speed_kmh", "--top-speed-kmh"),
            )
            missing = [key for key, _ in performance_fields if not fields[key].get().strip()]
            if missing:
                raise ValueError(
                    "Pour mettre à jour les performances, complète les 7 champs. "
                    "Champs manquants : " + ", ".join(missing)
                )
            for key, option in performance_fields:
                args += [option, fields[key].get().strip()]

            transmission_label = transmission_var.get()
            tire_profile_label = tire_profile_var.get()
            if transmission_label not in TRANSMISSION_OPTIONS:
                raise ValueError("Choisis une transmission valide.")
            if tire_profile_label not in TIRE_PROFILE_OPTIONS:
                raise ValueError("Choisis un profil d'adhérence valide.")
            try:
                gear_count = int(gear_count_var.get())
            except ValueError as exc:
                raise ValueError("Le nombre de vitesses doit être compris entre 4 et 8.") from exc
            if not 4 <= gear_count <= 8:
                raise ValueError("Le nombre de vitesses doit être compris entre 4 et 8.")
            args += [
                "--transmission", TRANSMISSION_OPTIONS[transmission_label],
                "--gear-count", str(gear_count),
                "--tire-profile", TIRE_PROFILE_OPTIONS[tire_profile_label],
            ]
            return args

        if mode == "convert" and existing_project.get("directory"):
            raise ValueError(
                "Un ADDON déjà généré est ouvert. Utilise « Mettre à jour les stats » ; "
                "ne relance pas REPLACE → ADDON sur ses propres BNDL."
            )
        hi = fields["hi"].get().strip()
        lo = fields["lo"].get().strip()
        if not Path(hi).is_file() or not Path(lo).is_file():
            raise ValueError("Sélectionne les deux fichiers HI et LO existants.")
        if mode == "inspect-performance":
            return ["-m", "nfs13_addon_maker", mode, "--hi", hi, "--lo", lo]
        vehicle_id = parse_id("vehicle_id")
        args = ["-m", "nfs13_addon_maker", mode, "--hi", hi, "--lo", lo, "--vehicle-id", vehicle_id]

        vehicle_class_label = vehicle_class_var.get()
        transmission_label = transmission_var.get()
        tire_profile_label = tire_profile_var.get()
        if vehicle_class_label not in VEHICLE_CLASS_OPTIONS:
            raise ValueError("Choisis une catégorie ADDON valide.")
        if transmission_label not in TRANSMISSION_OPTIONS:
            raise ValueError("Choisis une transmission valide.")
        if tire_profile_label not in TIRE_PROFILE_OPTIONS:
            raise ValueError("Choisis un profil d'adhérence valide.")
        try:
            gear_count = int(gear_count_var.get())
        except ValueError as exc:
            raise ValueError("Le nombre de vitesses doit être compris entre 4 et 8.") from exc
        if not 4 <= gear_count <= 8:
            raise ValueError("Le nombre de vitesses doit être compris entre 4 et 8.")
        args += [
            "--vehicle-class", VEHICLE_CLASS_OPTIONS[vehicle_class_label],
            "--transmission", TRANSMISSION_OPTIONS[transmission_label],
            "--gear-count", str(gear_count),
            "--tire-profile", TIRE_PROFILE_OPTIONS[tire_profile_label],
        ]

        performance_fields = (
            ("power_hp", "--power-hp"),
            ("peak_torque_nm", "--peak-torque-nm"),
            ("peak_torque_rpm", "--peak-torque-rpm"),
            ("peak_power_rpm", "--peak-power-rpm"),
            ("redline_rpm", "--redline-rpm"),
            ("mass_kg", "--mass-kg"),
            ("top_speed_kmh", "--top-speed-kmh"),
        )
        supplied = {key: fields[key].get().strip() for key, _ in performance_fields if fields[key].get().strip()}
        if supplied:
            missing = [key for key, _ in performance_fields if not fields[key].get().strip()]
            if missing:
                raise ValueError(
                    "Pour écrire les performances custom, complète toute la fiche technique. "
                    "Champs manquants : " + ", ".join(missing)
                )
            for key, option in performance_fields:
                args += [option, fields[key].get().strip()]
        if mode == "plan":
            return args

        donor_id = parse_id("donor_id", required=False)
        if donor_id:
            args += ["--donor-vehicle-id", donor_id]
        manufacturer_id, custom_name = selected_manufacturer()
        args += ["--manufacturer-id", str(manufacturer_id)]
        if custom_name:
            args += ["--manufacturer-name", custom_name]

        model = fields["model"].get().strip()
        if not model:
            raise ValueError("Le nom du modèle est obligatoire.")
        args += ["--model", model]

        for key, option in (("description", "--description"), ("year", "--year")):
            value = fields[key].get().strip()
            if value:
                args += [option, value]

        output_path = resolve_output_directory(
            fields["output"].get(),
            install_to_mods=auto_install_var.get(),
            mods_directory=fields["mods_dir"].get(),
            model=model,
            vehicle_id=vehicle_id,
        )
        destination_exists = output_path.exists() or output_path.is_symlink()
        if destination_exists:
            if output_path.is_symlink() or not output_path.is_dir():
                raise ValueError("La destination existe mais n'est pas un dossier ADDON remplaçable.")
            if not overwrite_existing_var.get():
                raise ValueError(
                    "Le dossier existe déjà. Coche « Mettre à jour un ADDON existant » pour le remplacer."
                    f"\n\nDestination : {output_path}"
                )
        args += ["--output", str(output_path)]
        if overwrite_existing_var.get():
            args.append("--overwrite")
        return args

    def run_command(mode: str) -> None:
        try:
            command = build_arguments(mode)
        except Exception as exc:
            messagebox.showerror("Paramètres invalides", str(exc))
            return

        if mode == "update-addon":
            confirmed = messagebox.askyesno(
                "Confirmer la mise à jour des performances",
                "Les performances custom vont être réécrites dans les BNDL HI et LO de cet ADDON.\n\n"
                "Le vehicleId, addon.json, les assets et les autres fichiers resteront inchangés. "
                "Les anciens HI/LO et le rapport sont conservés pour rollback si la publication échoue.\n\n"
                f"Dossier : {existing_project.get('directory')}\n\nContinuer ?",
                icon="warning",
            )
            if not confirmed:
                status.set("Mise à jour annulée.")
                return

        if mode == "convert" and "--overwrite" in command:
            output_index = command.index("--output")
            destination = Path(command[output_index + 1])
            if destination.exists():
                confirmed = messagebox.askyesno(
                    "Confirmer la mise à jour",
                    "Le dossier ADDON existant va être remplacé intégralement après validation des nouveaux BNDL.\n\n"
                    "Tous les fichiers actuels de ce dossier, y compris les fichiers ajoutés manuellement, "
                    "seront remplacés/supprimés. Le remplacement ne sera publié qu'après le read-back réussi.\n\n"
                    f"Destination : {destination}\n\nContinuer ?",
                    icon="warning",
                )
                if not confirmed:
                    status.set("Mise à jour annulée.")
                    return

        for button in buttons:
            button.configure(state="disabled")
        progress.start(10)
        status.set(
            "Inspection physique en lecture seule…" if mode == "inspect-performance"
            else "Aperçu en cours…" if mode == "plan"
            else "Mise à jour des performances de l'ADDON…" if mode == "update-addon"
            else "Génération et vérification des BNDL…"
        )
        result.delete("1.0", "end")
        result.insert("end", "Commande : python " + " ".join(command) + "\n\n")

        def worker() -> None:
            try:
                completed = subprocess.run(
                    [sys.executable, *command],
                    cwd=Path(__file__).resolve().parents[2],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                work_queue.put(("done", (mode, completed.returncode, completed.stdout, completed.stderr)))
            except Exception as exc:  # pragma: no cover - OS-specific subprocess errors
                work_queue.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def poll_queue() -> None:
        try:
            while True:
                kind, payload = work_queue.get_nowait()
                if kind == "makers":
                    makers = payload  # type: ignore[assignment]
                    apply_manufacturers(makers)
                    status.set(f"{len(makers)} constructeurs natifs chargés depuis le jeu.")
                    progress.stop()
                    for button in buttons:
                        button.configure(state="normal")
                    update_button.configure(state="normal" if existing_project else "disabled")
                elif kind == "maker_error":
                    status.set("Impossible de charger les constructeurs.")
                    result.insert("end", "Erreur de lecture des constructeurs : " + str(payload) + "\n")
                    progress.stop()
                    for button in buttons:
                        button.configure(state="normal")
                    if load_makers_button.winfo_exists():
                        load_makers_button.configure(state="normal")
                    if browse_game_button.winfo_exists():
                        browse_game_button.configure(state="normal")
                    update_button.configure(state="normal" if existing_project else "disabled")
                    messagebox.showerror("Constructeurs introuvables", str(payload))
                elif kind == "done":
                    mode, code, stdout, stderr = payload  # type: ignore[misc]
                    result.insert("end", stdout)
                    if stderr:
                        result.insert("end", "\n--- STDERR ---\n" + stderr)
                    if code == 0:
                        if mode in ("plan", "inspect-performance"):
                            status.set("Inspection terminée — aucun fichier écrit.")
                        elif mode == "update-addon":
                            status.set("Performances mises à jour — manifeste et assets préservés.")
                        else:
                            status.set("ADDON généré et vérifié.")
                    else:
                        status.set(f"Échec de la commande (code {code}).")
                        messagebox.showerror("Erreur Addon Maker", "La commande a échoué. Consulte le rapport dans la zone de sortie.")
                    for button in buttons:
                        button.configure(state="normal")
                    update_button.configure(state="normal" if existing_project else "disabled")
                    progress.stop()
                elif kind == "error":
                    status.set("Erreur pendant l'exécution.")
                    result.insert("end", str(payload) + "\n")
                    for button in buttons:
                        button.configure(state="normal")
                    update_button.configure(state="normal" if existing_project else "disabled")
                    progress.stop()
        except queue.Empty:
            pass
        root.after(100, poll_queue)

    inspect_button = ttk.Button(
        action_row, text="0. Inspecter le layout physique",
        command=lambda: run_command("inspect-performance"),
    )
    inspect_button.pack(side="left", padx=(0, 8))
    plan_button = ttk.Button(action_row, text="1. Analyser / Dry-run", command=lambda: run_command("plan"))
    plan_button.pack(side="left", padx=(0, 8))
    convert_button = ttk.Button(action_row, text="2. Générer l'ADDON", command=lambda: run_command("convert"))
    convert_button.pack(side="left", padx=(0, 8))
    update_button = ttk.Button(
        action_row,
        text="3. Mettre à jour les stats",
        command=lambda: run_command("update-addon"),
        state="disabled",
    )
    update_button.pack(side="left")
    buttons.extend([
        inspect_button, plan_button, convert_button, update_button,
        load_makers_button, browse_game_button, existing_addon_button,
    ])

    result.insert("end", "Sélectionne des BNDL HI/LO REPLACE pour une nouvelle conversion, ou ouvre un ADDON déjà généré pour modifier rapidement sa fiche technique.\n")
    result.insert("end", "Donneur vide = ID du véhicule REPLACE détecté automatiquement.\n")
    result.insert("end", "Fiche technique complète + Dry-run = aperçu mathématique de la courbe Hermite et diagnostic de compatibilité physique.\n")
    result.insert("end", "Générer l'ADDON = écrit les performances custom dans HI/LO seulement si l'inspecteur résout tous les champs requis dans les deux variantes.\n")
    result.insert("end", "Les tangentes, masses, vitesses aéro et rapports finaux sont traités à partir des offsets Genesys détectés dans chaque BNDL.\n")
    result.insert("end", "Catégorie = addon.json ; transmission / nombre de rapports / profil pneus restent en aperçu et ne remplacent pas la configuration du donneur.\n")
    result.insert("end", "Le 0–100 et les notes Rollout restent hérités du donneur jusqu'à calibration du modèle de jeu.\n")
    result.insert("end", "Installation automatique décochée par défaut : si activée, l'ADDON est généré directement dans le dossier mods choisi.\n")
    result.insert("end", "Mise à jour : coche la case de remplacement ; seul un dossier Addon Maker valide du même vehicleId peut être remplacé, après confirmation.\n")

    if game_dir_initial:
        root.after(250, lambda: load_maker_list(show_message=False))
    else:
        manufacturer_combo.configure(values=[CUSTOM_OPTION])
        manufacturer_var.set(CUSTOM_OPTION)
    root.after(100, poll_queue)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
