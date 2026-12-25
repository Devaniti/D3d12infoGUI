file(GLOB_RECURSE SourceList CONFIGURE_DEPENDS *.cpp)
file(GLOB_RECURSE HeaderList CONFIGURE_DEPENDS *.h *.hpp)
file(GLOB_RECURSE ResourceList CONFIGURE_DEPENDS assets/*)
set(GeneratedFiles ${CMAKE_CURRENT_BINARY_DIR}/embed.h)

option(EMBED_D3D12INFO "Whether to embed D3d12info binaries self extract later" ON)
set(D3D12INFO_PATH "" CACHE STRING "If EMBED_D3D12INFO is ON, overrides default path for D3d12info binaries to embed")

add_executable(GUI WIN32 ${SourceList} ${HeaderList} ${GeneratedFiles} ${ResourceList})

set_property(TARGET GUI PROPERTY
        MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

if(CMAKE_CXX_COMPILER_ID MATCHES "MSVC")
    target_compile_definitions(GUI PRIVATE UNICODE _UNICODE)
endif()

target_include_directories(GUI
    PUBLIC public
    PRIVATE private
    PRIVATE ${CMAKE_CURRENT_BINARY_DIR}
)

target_precompile_headers(GUI
    PUBLIC public/precompiled_header.h
)

set_source_files_properties(${HeaderList} ${GeneratedFiles} PROPERTIES HEADER_FILE_ONLY TRUE)
set_source_files_properties(${GeneratedFiles} PROPERTIES GENERATED TRUE)
source_group(TREE ${CMAKE_CURRENT_SOURCE_DIR} FILES ${SourceList} ${HeaderList})

target_link_libraries(GUI Dwmapi.lib)

set_property(TARGET GUI PROPERTY VS_DEBUGGER_COMMAND_ARGUMENTS "")

set_target_properties(GUI
    PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin"
)

# Pack GUI web page with webpack
find_program(NPM_EXECUTABLE NAMES npm.cmd npm REQUIRED DOC "npm, installed as part of Node.js")

set(FrontendFolder ${CMAKE_SOURCE_DIR}/frontend)
set(HTMLFolder ${CMAKE_CURRENT_SOURCE_DIR}/html)
file(GLOB_RECURSE FrontendSources CONFIGURE_DEPENDS ${FrontendFolder}/assets/*)
list(FILTER FrontendSources EXCLUDE REGEX "/assets/html_website/")

# Outputs are touched explicitly, since their timestamps are not guaranteed to be updated
# (e.g. webpack doesn't rewrite files if their content didn't change)
add_custom_command(
    OUTPUT ${FrontendFolder}/node_modules/.package-lock.json
    COMMAND ${NPM_EXECUTABLE} ci
    COMMAND ${CMAKE_COMMAND} -E touch ${FrontendFolder}/node_modules/.package-lock.json
    DEPENDS ${FrontendFolder}/package-lock.json
    WORKING_DIRECTORY ${FrontendFolder}
    COMMENT "Installing frontend dependencies"
    VERBATIM
)
add_custom_command(
    OUTPUT ${HTMLFolder}/index.html
    COMMAND ${NPM_EXECUTABLE} run build-gui
    COMMAND ${CMAKE_COMMAND} -E touch ${HTMLFolder}/index.html
    DEPENDS ${FrontendSources} ${FrontendFolder}/gui-webpack.js ${FrontendFolder}/gui-webpack.config.js ${FrontendFolder}/package.json ${FrontendFolder}/node_modules/.package-lock.json
    WORKING_DIRECTORY ${FrontendFolder}
    COMMENT "Packing GUI web page"
    VERBATIM
)

set(CommonFileEmbedArguments python "${CMAKE_CURRENT_SOURCE_DIR}/private/embed.py" "${CMAKE_CURRENT_BINARY_DIR}/embed.h" ${CMAKE_SOURCE_DIR}/../LICENSE D3d12infoGUI_LICENSE.txt ${HTMLFolder} .)
set(CommonFileEmbedDependencies ${CMAKE_CURRENT_SOURCE_DIR}/private/embed.py ${CMAKE_SOURCE_DIR}/../LICENSE ${HTMLFolder}/index.html)

set(CustomFolderEmbedArguments "${D3D12INFO_PATH}/D3d12info.exe" D3d12info.exe "${D3D12INFO_PATH}/D3d12info_preview.exe" D3d12info_preview.exe "${D3D12INFO_PATH}/amd_ags_x64.dll" amd_ags_x64.dll "${D3D12INFO_PATH}/D3D12/D3D12Core.dll" D3D12/D3D12Core.dll "${D3D12INFO_PATH}/D3D12_preview/D3D12Core.dll" D3D12_preview/D3D12Core.dll "${D3D12INFO_PATH}/LICENSE.txt" D3d12info_LICENSE.txt)
set(CustomFolderEmbedDependencies ${D3D12INFO_PATH}/D3d12info.exe ${D3D12INFO_PATH}/D3d12info_preview.exe ${D3D12INFO_PATH}/amd_ags_x64.dll ${D3D12INFO_PATH}/D3D12/D3D12Core.dll ${D3D12INFO_PATH}/D3D12_preview/D3D12Core.dll ${D3D12INFO_PATH}/LICENSE.txt)

set(BuildFolderEmbedArguments "${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3d12info.exe" D3d12info.exe "${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3d12info_preview.exe" D3d12info_preview.exe "${CMAKE_BINARY_DIR}/bin/$<CONFIG>/amd_ags_x64.dll" amd_ags_x64.dll "${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3D12/D3D12Core.dll" D3D12/D3D12Core.dll "${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3D12_preview/D3D12Core.dll" D3D12_preview/D3D12Core.dll "${CMAKE_SOURCE_DIR}/external/D3d12info/LICENSE.txt" D3d12info_LICENSE.txt)
set(BuildFolderEmbedDependencies ${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3d12info.exe ${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3d12info_preview.exe ${CMAKE_BINARY_DIR}/bin/$<CONFIG>/amd_ags_x64.dll ${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3D12/D3D12Core.dll ${CMAKE_BINARY_DIR}/bin/$<CONFIG>/D3D12_preview/D3D12Core.dll ${CMAKE_SOURCE_DIR}/external/D3d12info/LICENSE.txt)

if (EMBED_D3D12INFO)
    if (D3D12INFO_PATH)
        # Embed D3d12info from custom folder
        add_custom_command(
            OUTPUT ${CMAKE_CURRENT_BINARY_DIR}/embed.h
            COMMAND ${CommonFileEmbedArguments} ${CustomFolderEmbedArguments}
            DEPENDS ${CommonFileEmbedDependencies} ${CustomFolderEmbedDependencies}
        )
    else()
        # Build D3d12info and embed it
        add_dependencies(GUI D3d12info D3d12info_preview)
        add_custom_command(
            OUTPUT ${CMAKE_CURRENT_BINARY_DIR}/embed.h
            COMMAND ${CommonFileEmbedArguments} ${BuildFolderEmbedArguments}
            DEPENDS ${CommonFileEmbedDependencies} ${BuildFolderEmbedDependencies}
        )
    endif()
else()
    # Don't embed D3d12info, build it and run from the working directory
    target_compile_definitions(GUI PRIVATE USE_D3D12INFO_FROM_WORKING_DIRECTORY=1)
    add_dependencies(GUI D3d12info D3d12info_preview)
    add_custom_command(
        OUTPUT ${CMAKE_CURRENT_BINARY_DIR}/embed.h
        COMMAND ${CommonFileEmbedArguments}
        DEPENDS ${CommonFileEmbedDependencies}
    )
endif()

set_target_properties(GUI PROPERTIES VS_DEBUGGER_ENVIRONMENT "D3D12INFOGUI_DISABLE_SUBMISSIONS=1")
