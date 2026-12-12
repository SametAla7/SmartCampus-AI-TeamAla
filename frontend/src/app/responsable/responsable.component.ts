import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ResponsableEntretienTabComponent } from './tabs/entretien/entretien.component';
import { ResponsableStatistiquesTabComponent } from './tabs/statistiques/statistiques.component';
import { DocumentManagementComponent } from '../documents/document-management.component';

type ResponsableTab = 'entretiens' | 'statistiques' | 'documents';

@Component({
  selector: 'app-responsable',
  standalone: true,
  imports: [CommonModule, ResponsableEntretienTabComponent, ResponsableStatistiquesTabComponent, DocumentManagementComponent],
  templateUrl: './responsable.component.html',
  styleUrls: ['./responsable.component.css']
})
export class ResponsableComponent {
  activeTab: ResponsableTab = 'entretiens';

  selectTab(tab: ResponsableTab): void {
    this.activeTab = tab;
  }
}

