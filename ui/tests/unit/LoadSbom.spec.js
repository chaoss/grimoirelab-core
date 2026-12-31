/* eslint-env es2021 */

import LoadSbom from '@/views/Repo/LoadSbom.vue'
import { describe, expect, test } from 'vitest'
import { shallowMount } from '@vue/test-utils'
// jsdom's File can't be read with Response, which LoadSbom uses to read the file
import { File } from 'node:buffer'

const sbom = {
  SPDXID: 'SPDXRef-DOCUMENT',
  spdxVersion: 'SPDX-2.3',
  packages: [
    {
      name: 'grimoirelab-core',
      downloadLocation: 'git+https://github.com/chaoss/grimoirelab-core.git'
    },
    {
      name: 'forgejo-aneksajo',
      downloadLocation: 'https://git.fb1.uni-bremen.de/davrot/forgejo-aneksajo.git'
    },
    {
      name: 'forgejo',
      downloadLocation: 'NOASSERTION',
      homepage: 'git+https://codeberg.org/forgejo/forgejo'
    },
    {
      name: 'project',
      downloadLocation: 'https://example.com/downloads/project-1.0.tar.gz'
    }
  ]
}

describe('views/Repo/LoadSbom', () => {
  test('Loads repositories from GitHub and from other Git hosts', async () => {
    globalThis.CSS = {
      supports: () => true
    }

    const { default: vuetify } = await import('@/plugins/vuetify')

    const wrapper = shallowMount(LoadSbom, {
      global: {
        plugins: [vuetify]
      }
    })
    const file = new File([JSON.stringify(sbom)], 'sbom.json', { type: 'application/json' })

    await wrapper.vm.loadFile(file)

    expect(wrapper.vm.form.error).toBeNull()
    expect(wrapper.emitted('update:repos')[0][0]).toEqual([
      {
        datasource: 'github',
        url: 'https://github.com/chaoss/grimoirelab-core',
        has_issues: true,
        has_pull_requests: true
      },
      {
        datasource: 'git',
        url: 'https://git.fb1.uni-bremen.de/davrot/forgejo-aneksajo',
        has_issues: false,
        has_pull_requests: false
      },
      {
        datasource: 'git',
        url: 'https://codeberg.org/forgejo/forgejo',
        has_issues: false,
        has_pull_requests: false
      }
    ])
  })
})
