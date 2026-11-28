import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ResponsableEntretienTabComponent } from './tabs/entretien/entretien.component';
import { ResponsableStatistiquesTabComponent } from './tabs/statistiques/statistiques.component';

type ResponsableTab = 'entretiens' | 'statistiques';

@Component({
  selector: 'app-responsable',
  standalone: true,
  imports: [CommonModule, ResponsableEntretienTabComponent, ResponsableStatistiquesTabComponent],
  templateUrl: './responsable.component.html',
  styleUrls: ['./responsable.component.css']
})
export class ResponsableComponent {
  activeTab: ResponsableTab = 'entretiens';

  selectTab(tab: ResponsableTab): void {
    this.activeTab = tab;
  }
}

