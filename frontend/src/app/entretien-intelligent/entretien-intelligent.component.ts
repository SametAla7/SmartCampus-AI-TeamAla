import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { AuthService } from '../services/auth.service';

interface Parcours { id: string; nom: string; etablissement: string; }
interface Question { id: string; competence: string; difficulte: string; type_question: 'QCM' | 'TEXTE'; enonce: string; options: string[] | null; numero: number; total: number; }
interface CompetenceResultat { competence: string; score: number; niveau: string; nombre_questions: number; reponses_non_fiables: number; }
interface ReponseDetail { enonce: string; competence: string; reponse_donnee: string; reponse_attendue: string; correct: boolean; score: number; feedback: string; evaluation_fiable: boolean; motif_incertitude: string | null; }
interface Rapport { score_global: number; niveau: string; 'compétences_maîtrisées': string[]; points_a_ameliorer: string[]; detail_par_competence: CompetenceResultat[]; recommandation: string; reponses: ReponseDetail[]; reponses_non_fiables: string[]; avertissement: string | null; }
interface EntretienState {
  id: string;
  statut: 'EN_COURS' | 'TERMINE';
  difficulte_courante: string;
  index_courant: number;
  total_questions: number;
  question: Question | null;
  dernier_feedback: string | null;
  score_global: number | null;
  niveau_resultat: string | null;
  rapport: Rapport | null;
}

@Component({
  selector: 'app-entretien-intelligent',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './entretien-intelligent.component.html',
  styleUrls: ['./entretien-intelligent.component.css']
})
export class EntretienIntelligentComponent implements OnInit {
  private http = inject(HttpClient);
  private auth = inject(AuthService);
  router = inject(Router);

  parcours: Parcours[] = [];
  parcoursId = '';
  state: EntretienState | null = null;
  reponse = '';
  busy = false;
  error = '';

  ngOnInit(): void {
    this.http.get<{ items: Parcours[] }>('/api/parcours').subscribe({
      next: r => {
        this.parcours = r.items;
        if (r.items.length) this.parcoursId = r.items[0].id;
      },
      error: () => this.error = 'Impossible de charger les formations.'
    });
    this.http.get<EntretienState[]>('/api/entretien-intelligent/sessions').subscribe({
      next: sessions => {
        const active = sessions.find(s => s.statut === 'EN_COURS');
        if (active) this.state = active;
      },
      error: () => undefined
    });
  }

  demarrer(): void {
    if (!this.parcoursId) return;
    this.busy = true;
    this.error = '';
    this.http.post<EntretienState>('/api/entretien-intelligent/sessions', {
      parcours_id: this.parcoursId,
      nombre_questions: 6
    }).subscribe({
      next: state => { this.state = state; this.reponse = ''; this.busy = false; },
      error: err => { this.busy = false; this.error = err.error?.detail ?? 'Impossible de démarrer l’entretien.'; }
    });
  }

  soumettre(): void {
    if (!this.state || !this.reponse.trim()) return;
    const reponse = this.reponse.trim();
    this.busy = true;
    this.error = '';
    this.http.post<EntretienState>(`/api/entretien-intelligent/sessions/${this.state.id}/reponses`, { reponse }).subscribe({
      next: state => { this.state = state; this.reponse = ''; this.busy = false; },
      error: err => { this.busy = false; this.error = err.error?.detail ?? 'La réponse n’a pas pu être enregistrée.'; }
    });
  }

  logout(): void {
    this.auth.logout();
    this.router.navigate(['/login']);
  }
}
