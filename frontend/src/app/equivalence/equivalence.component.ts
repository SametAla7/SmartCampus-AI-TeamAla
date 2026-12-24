import { CommonModule } from '@angular/common';
import { Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { AuthService } from '../services/auth.service';

interface Parcours { id: string; nom: string; etablissement: string; }
interface Candidature { id: string; parcours: Parcours; }
interface Matiere { nom_matiere: string; note?: number | null; credits?: number | null; heures?: number | null; description?: string | null; }
interface Correspondance { matiere_source: string; matiere_cible: string; statut: string; score: number; commentaire?: string; }
interface DemandeEq {
  id: string; statut: string; parcours_cible_id: string; etablissement_origine?: string; formation_origine?: string;
  score_global?: number | null; rapport?: string | null; commentaire_decision?: string | null;
  matieres: Matiere[]; correspondances: Correspondance[];
}

@Component({
  selector: 'app-equivalence',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './equivalence.component.html',
  styleUrls: ['./equivalence.component.css']
})
export class EquivalenceComponent implements OnInit {
  private http = inject(HttpClient);
  private auth = inject(AuthService);
  private router = inject(Router);
  private apiUrl = '/api';

  parcours: Parcours[] = [];
  candidatures: Candidature[] = [];
  demandes: DemandeEq[] = [];
  selected: DemandeEq | null = null;

  // form
  parcoursCibleId = '';
  candidatureId = '';
  etablissementOrigine = '';
  formationOrigine = '';
  matieres: Matiere[] = [{ nom_matiere: '', note: null, credits: null, heures: null, description: '' }];

  loading = true;
  saving = false;
  analyzing = false;
  error = '';
  success = '';

  ngOnInit(): void {
    this.loadAll();
  }

  get initials(): string {
    const name = this.auth.getUser()?.nom?.trim() || 'C';
    return name.split(/\s+/).map(p => p[0]).join('').slice(0, 2).toUpperCase();
  }

  addMatiere(): void { this.matieres.push({ nom_matiere: '', note: null, credits: null, heures: null, description: '' }); }
  removeMatiere(i: number): void { if (this.matieres.length > 1) this.matieres.splice(i, 1); }

  submit(): void {
    if (!this.parcoursCibleId) { this.error = 'Selectionnez un parcours cible.'; return; }
    const matieres = this.matieres.filter(m => m.nom_matiere && m.nom_matiere.trim());
    if (!matieres.length) { this.error = 'Ajoutez au moins une matiere.'; return; }
    this.saving = true; this.error = ''; this.success = '';
    const body: any = {
      parcours_cible_id: this.parcoursCibleId,
      etablissement_origine: this.etablissementOrigine || null,
      formation_origine: this.formationOrigine || null,
      matieres: matieres.map(m => ({
        nom_matiere: m.nom_matiere.trim(),
        note: m.note === null || m.note === undefined || m.note === ('' as any) ? null : Number(m.note),
        credits: m.credits === null || m.credits === undefined || m.credits === ('' as any) ? null : Number(m.credits),
        heures: m.heures === null || m.heures === undefined || m.heures === ('' as any) ? null : Number(m.heures),
        description: m.description || null
      }))
    };
    if (this.candidatureId) body.candidature_id = this.candidatureId;
    this.http.post<DemandeEq>(`${this.apiUrl}/equivalences`, body).subscribe({
      next: d => {
        this.demandes = [d, ...this.demandes];
        this.selected = d;
        this.success = 'Dossier d\'equivalence cree. Vous pouvez lancer la pre-analyse.';
        this.saving = false;
        this.matieres = [{ nom_matiere: '', note: null, credits: null, heures: null, description: '' }];
      },
      error: err => { this.error = err.error?.detail ?? 'Creation impossible.'; this.saving = false; }
    });
  }

  analyze(d: DemandeEq): void {
    this.analyzing = true; this.error = ''; this.success = '';
    this.http.post<DemandeEq>(`${this.apiUrl}/equivalences/${d.id}/analyze`, {}).subscribe({
      next: res => {
        this.selected = res;
        this.demandes = this.demandes.map(x => x.id === res.id ? res : x);
        this.success = 'Pre-analyse generee. La decision finale reste humaine.';
        this.analyzing = false;
      },
      error: err => { this.error = err.error?.detail ?? 'Analyse impossible.'; this.analyzing = false; }
    });
  }

  select(d: DemandeEq): void { this.selected = d; this.error=''; this.success=''; }

  logout(): void { this.auth.logout(); this.router.navigate(['/login']); }
  back(): void { this.router.navigate(['/dossier']); }

  private loadAll(): void {
    let pending = 3;
    const done = () => { pending--; if (pending <= 0) this.loading = false; };
    this.http.get<{ items: Parcours[] }>(`${this.apiUrl}/parcours`).subscribe({ next: r => { this.parcours = r.items; if (!this.parcoursCibleId && r.items[0]) this.parcoursCibleId = r.items[0].id; done(); }, error: () => done() });
    this.http.get<{ items: Candidature[] }>(`${this.apiUrl}/candidatures?limit=20`).subscribe({ next: r => { this.candidatures = r.items; if (r.items[0]) this.candidatureId = r.items[0].id; done(); }, error: () => done() });
    this.http.get<DemandeEq[]>(`${this.apiUrl}/equivalences`).subscribe({ next: r => { this.demandes = r; this.selected = r[0] ?? null; done(); }, error: () => { this.demandes = []; done(); } });
  }
}
